"""
Where configuration comes from, and where data lives.

TWO RULES, AND EVERYTHING ELSE FOLLOWS FROM THEM.

1. CODE AND DATA NEVER SHARE A FOLDER.
   The data root used to be `backend/data`, inside the application itself.
   That single fact made bundling dangerous: any installer packaging the app
   folder would sweep up whatever cases happened to be sitting there, and any
   update overwriting the app folder could take a firm's data with it. Data now
   lives outside the app, always, so "will my test data get shipped?" stops
   being a question anyone has to remember to ask.

2. A SETTING CAN COME FROM THE ENVIRONMENT OR FROM A FILE, AND THE ENVIRONMENT
   WINS.
   Those two sources are for two different people. A developer sets environment
   variables, usually through .env, and wants them to take effect immediately.
   A firm has never seen a terminal and sets things on a settings page, which
   writes settings.json into the data folder. The same code serves both, with
   no branch anywhere and no build flag: whatever a developer exports overrides
   the file, and a machine with nothing exported reads the file.

   This is also why settings.json lives in the DATA folder and not the app
   folder. An app update replaces the app folder wholesale; a firm's licence
   key and API keys must survive that without anyone thinking about it.
"""
from __future__ import annotations

import json
import os
import platform
import threading
from pathlib import Path
from typing import Any, Optional

BASE_DIR = Path(__file__).resolve().parents[2]          # .../backend

# .env is a DEVELOPER'S file. It is never shipped and an installed app will not
# have one; loading it when present costs nothing and keeps `python -m uvicorn`
# working exactly as it does today.
try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass


def _default_data_root() -> Path:
    """Where data goes when nothing says otherwise — never inside the app.

    ProgramData on Windows because this is a HOST application: one machine
    serves the whole office, and the data belongs to the machine rather than to
    whichever user happens to be logged in when it starts. It is also a
    location a firm's own backup software already knows about, which matters
    when the entire backup story is "copy this folder".
    """
    # The folder's name comes from channel.json: "Paraplanner" for the live app,
    # unchanged, and a different one for the demo app so the two never share data.
    from app import channel as _channel
    return _channel.default_data_root(platform.system() == "Windows",
                                      os.getenv("PROGRAMDATA") or "")


DATA_ROOT = Path(os.getenv("PP_DATA_ROOT", _default_data_root()))
DATA_ROOT.mkdir(parents=True, exist_ok=True)

SETTINGS_FILE = DATA_ROOT / "settings.json"

# RLock, not Lock. set_many() reads the current settings while holding the
# lock, and that read may itself need to load the file — the same thread taking
# the same lock twice. A plain Lock deadlocks there, and it deadlocks on the
# FIRST save on a fresh install, which is every install.
_lock = threading.RLock()
_cache: Optional[dict] = None


def _load() -> dict:
    global _cache
    if _cache is not None:
        return _cache
    # Before the passphrase is typed the settings file can't be read: give the few values
    # needed to start (kept beside the lock, never a key), and don't remember the answer.
    from app.storage import vault
    if vault.locked():
        return vault.boot_values()
    with _lock:
        if _cache is None:
            try:
                _cache = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            except Exception:                       # noqa: BLE001
                # Missing is normal — a fresh install has no settings yet.
                # Corrupt is treated the same: an unreadable file must not stop
                # the app booting, because the settings page is the only way to
                # fix it and that page needs the app running.
                _cache = {}
            if _migrate_names(_cache):
                try:
                    SETTINGS_FILE.write_text(json.dumps(_cache, indent=2), encoding="utf-8")
                except Exception:                   # noqa: BLE001
                    pass
    return _cache


_PROVIDER_KEYS = {"PP_OPENROUTER_API_KEY", "PP_OPENAI_API_KEY", "PP_NVIDIA_API_KEY"}


def _migrate_names(data: dict) -> bool:
    """Carry a settings file written by an older version to the current names."""
    changed = False
    if not data.get("PP_LICENCE_KEY"):
        old = [k for k, v in data.items() if v and k.startswith("PP_")
               and k.endswith("_API_KEY") and k not in _PROVIDER_KEYS]
        if len(old) == 1:
            data["PP_LICENCE_KEY"] = data.pop(old[0])
            changed = True
    if not data.get("PP_RES_URL"):
        old = [k for k, v in data.items() if v and k.startswith("PP_") and k.endswith("_API_URL")]
        if len(old) == 1:
            data["PP_RES_URL"] = data.pop(old[0])
            changed = True
    return changed


# WHAT A FIRM MAY SET, DECLARED ONCE.
#
# The settings page, the masking in all_settings(), and the save endpoint all
# read this list. Declaring it in three places is how a field ends up editable
# on the page but unreadable by the code, or vice versa.
#
# `secret` decides two things: the value is never returned to the browser, and a
# blank submission means "leave it alone" rather than "clear it". Anything
# NOT on this list cannot be written through the API — a firm's settings page is
# not a general-purpose writer into the app's configuration.
# MANAGED BY THE SUPPLIER, NOT BY THE FIRM.
#
# These arrive with activation and are not editable on the settings page. The
# reasons differ per field and all three matter:
#
#   PP_OPENROUTER_API_KEY  decides whose account pays. A firm that can type one
#                          can substitute their own, and the billing this
#                          product runs on quietly stops matching what is used.
#                          It is also the field that disclosed which router is
#                          behind the product, simply by being labelled.
#   PP_RES_URL         is our address, not theirs. There was never a reason
#                          for a firm to type it.
#   PP_CONTROL_URL         used to say "leave blank to switch reporting off
#                          entirely", which was true. A firm that left it blank
#                          kept working and stopped being visible — which is
#                          how a comprehension run came to be discovered on an
#                          invoice rather than on the dashboard.
#   PP_FIRM_NAME           is chosen when the licence is issued, so what they
#                          see and what we see match by construction rather
#                          than by someone typing carefully.
#
# They are still ordinary settings underneath: stored in settings.json, read by
# get(), overridable by a developer's environment. Only the settings PAGE stops
# writing them.
MANAGED_SETTINGS = [
    {"key": "PP_FIRM_NAME", "label": "Firm"},
    {"key": "PP_OPENROUTER_API_KEY", "label": "Model access", "secret": True},
    {"key": "PP_RES_URL", "label": "Resource service"},
    {"key": "PP_CONTROL_URL", "label": "Usage reporting"},
]

EDITABLE_SETTINGS = [
    {
        "key": "PP_LICENCE_KEY",
        "label": "Licence key",
        "secret": True,
        # THE ONLY THING A FIRM TYPES. Everything else — firm name, model
        # access, kit address, reporting address — arrives when this key is
        # activated. Re-entering a key here is how a firm is moved to a new
        # licence or a new control plane.
        "help": "Issued by your supplier. Everything else this installation "
                "needs arrives when it is activated.",
    },
]

# Read-only elsewhere in the app; listed so the page can show it and nobody goes
# looking for a field that does not exist.
_EDITABLE_KEYS = {f["key"] for f in EDITABLE_SETTINGS}


def get(key: str, default: Any = None) -> Any:
    """One setting, environment first, then settings.json, then the default."""
    env = os.getenv(key)
    if env not in (None, ""):
        return env
    value = _load().get(key)
    return default if value in (None, "") else value


def set_many(values: dict) -> None:
    """Write settings and apply them immediately.

    Written to a temporary file and moved into place, so a crash mid-write
    cannot leave a half-file that reads as "no licence key" on next boot.
    """
    global _cache
    with _lock:
        current = dict(_load())
        for k, v in values.items():
            if v is None:
                current.pop(k, None)
            else:
                current[k] = v
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)
        _cache = current

    # Modules that read a value once at import, or cache what they read, must be
    # told — or a key saved on the settings page would not take effect until the
    # next restart, which on a machine the whole office is using means "not
    # today".
    #
    # EACH IN ITS OWN try/except, deliberately. One list, one shared handler, and
    # a failure in the first notification silently skips the rest; the symptom
    # would be "saving the licence key works but saving the model key doesn't",
    # which is a genuinely horrible thing to debug. A save that has already been
    # written to disk must never be reported as failed, so nothing here raises.
    # Each notification is scoped to the keys that affect it. Not for speed —
    # for termination. telemetry.install_id() writes PP_INSTALL_ID through THIS
    # function, so notifying telemetry on every save means a save triggering a
    # heartbeat triggering a save. Both settle, but only by accident; scoping
    # means the cycle cannot form in the first place.
    changed = set(values)

    try:
        from app.services import res_client
        res_client.reload_settings()
    except Exception:                               # noqa: BLE001
        pass

    if changed & {"PP_OPENROUTER_API_KEY", "PP_OPENAI_API_KEY", "PP_NVIDIA_API_KEY"}:
        try:
            # The catalog caches "No API key set" exactly like a successful
            # fetch, for 15 minutes. Without this, a correct key looks wrong for
            # a quarter of an hour and every model dropdown stays empty.
            from app.services import model_catalog
            model_catalog.invalidate_cache()
        except Exception:                           # noqa: BLE001
            pass

    if changed & {"PP_CONTROL_URL", "PP_LICENCE_KEY", "PP_FIRM_NAME"}:
        try:
            # Reporting decides at startup whether to run and returns early when
            # the licence key is missing. Saving that key is exactly the moment
            # the decision becomes wrong, so ask again. start() is safe to
            # re-call and the heartbeat is idempotent on the Worker side.
            from app.services import telemetry
            telemetry.start()
        except Exception:                           # noqa: BLE001
            pass


def managed_settings() -> dict:
    """What activation supplied, described but never disclosed.

    Shown so an owner can confirm the installation is set up and see what it is
    pointed at, without any of it being editable or any secret leaving here. A
    settings page that shows nothing about the model key is indistinguishable
    from one where activation silently failed.
    """
    out = {}
    for field in MANAGED_SETTINGS:
        key = field["key"]
        value = get(key)
        out[key] = {
            "label": field["label"],
            "set": bool(value),
            "secret": bool(field.get("secret")),
            # A secret is reported as present or absent and never described —
            # not even a fingerprint. The firm has no use for one, and a
            # fingerprint on a screen is one more thing that can be read over a
            # shoulder or pasted into a support ticket.
            "value": None if field.get("secret") else (str(value) if value else None),
        }
    return out


def all_settings() -> dict:
    """Everything currently set, for the settings page. Secrets are MASKED.

    The page needs to show that a key is present without handing it back to
    the browser: a settings page that returns live credentials turns one
    logged-in session into a copy of every key the firm holds.
    """
    out = {}
    for field in EDITABLE_SETTINGS:
        key = field["key"]
        value = get(key)
        source = "environment" if os.getenv(key) not in (None, "") else "settings"
        if not value:
            out[key] = {"set": False, "from": None, "secret": field["secret"],
                        "label": field["label"], "help": field["help"],
                        "locked": False}
            continue
        out[key] = {
            "set": True,
            "from": source,
            "secret": field["secret"],
            "label": field["label"],
            "help": field["help"],
            # A value coming from the environment CANNOT be changed here — get()
            # puts the environment first, so a save would be written to disk and
            # then ignored. Saying so is the difference between a confusing
            # afternoon and a one-line explanation.
            "locked": source == "environment",
            # Secrets get a fingerprint, never the value. Enough to tell two keys
            # apart when checking which one is installed; not enough to use.
            # PP_OPENAI_API_KEY and PP_NVIDIA_API_KEY are gone from this list:
            # PROVIDERS holds only OpenRouter now, so nothing read them, and two
            # boxes on a settings page that do nothing invite a support call.
            "hint": _fingerprint(value) if field["secret"] else str(value),
        }
    return out


def _fingerprint(value: str) -> str:
    """Show that a secret is present without handing it back.

    Short values are not shown at all rather than shown mostly-intact: a
    12-character key with its first six and last four visible is two characters
    from being disclosed.
    """
    text = str(value)
    if len(text) < 16:
        return "set"
    return f"{text[:6]}…{text[-4:]} ({len(text)} characters)"


def check_data_location() -> Optional[str]:
    """Warn if data was left behind in the old in-app folder.

    Returns a message, or None when there is nothing to say. Deliberately does
    NOT move anything: silently relocating a firm's cases is the kind of thing
    that goes wrong once and costs a day to unpick. Better to say plainly that
    the data is over there and let a person move it.
    """
    legacy = BASE_DIR / "data"
    if not legacy.is_dir() or legacy.resolve() == DATA_ROOT.resolve():
        return None
    has_cases = any(legacy.glob("*/clients"))
    if not has_cases:
        return None
    new_has_cases = any(DATA_ROOT.glob("*/clients"))
    if new_has_cases:
        return (f"Old data is still present at {legacy}. The app is using "
                f"{DATA_ROOT}. Delete the old folder once you have checked it.")
    return (f"DATA NOT FOUND WHERE EXPECTED.\n"
            f"  Cases were found in the old location : {legacy}\n"
            f"  The app is now reading from          : {DATA_ROOT}\n"
            f"Move the contents across before using the app, or the firm will "
            f"appear to have lost every case.")
