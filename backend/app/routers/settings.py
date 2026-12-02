"""
The settings page's API. Owner only.

WHY THIS EXISTS
The OpenRouter key and the kit licence lived in backend/.env and nowhere else.
That is fine for a developer and impossible for a firm: an installed app has no
.env, and no adviser is going to open one. Until these could be entered in a
browser, the product could not be handed to anybody.

TWO RULES THAT SHAPE EVERY ENDPOINT BELOW

1. A SAVE IS NEVER BLOCKED BY A FAILED TEST.
   The obvious design — validate, then save only if valid — locks a firm out of
   the one screen they need at the worst possible moment. Their internet
   hiccups, or the kit service is briefly down, and a perfectly correct key
   cannot be saved. So: the save always writes, and the status of each value is
   reported straight afterwards. A wrong key is easy to fix. A page that
   refuses to save is not.

2. A SECRET IS WRITE-ONLY, AND BLANK MEANS "LEAVE IT".
   GET never returns a key, only a fingerprint. A blank field on save means
   unchanged, not cleared — otherwise loading the page (which shows blanks,
   because it cannot show secrets) and pressing Save would wipe every
   credential the firm has. Clearing is an explicit, separate act.
"""
from __future__ import annotations

import os
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional

from app.core import settings as st
from app.routers.auth import require_owner
from app.services import auth

settings_router = APIRouter(prefix="/api/settings", tags=["settings"])


class SaveBody(BaseModel):
    """Every field optional, and None means "not submitted".

    None and "" are deliberately different: None is a field the page did not
    send, "" is a field the person emptied on purpose. For a secret, only the
    first is honoured — see CLEAR_ME below.
    """
    PP_LICENCE_KEY: Optional[str] = None
    # The four supplier-managed fields are deliberately ABSENT from this model
    # rather than present-and-ignored. Pydantic drops unknown fields, so an old
    # cached copy of the settings page submitting a firm name gets a successful
    # save that changes nothing — which is the right outcome, and better than a
    # validation error on a screen somebody is trying to fix something from.


# Removing a credential has to be possible, and it has to be impossible by
# accident. An explicit sentinel does both: nothing a person types into a key
# field will match it, and no empty form submission can produce it.
CLEAR_ME = "__clear__"


@settings_router.get("")
def get_settings(user=Depends(require_owner)):
    """Current configuration, secrets masked, plus where each value came from."""
    from app.services import activation
    return {
        "fields": st.EDITABLE_SETTINGS,
        "values": st.all_settings(),
        # Supplied by activation, shown but not editable. Separate key so the
        # page cannot accidentally render them as inputs.
        "managed": st.managed_settings(),
        "activation": activation.state(),
        "data_root": str(st.DATA_ROOT),
        "settings_file": str(st.SETTINGS_FILE),
    }


@settings_router.post("")
def save_settings(body: SaveBody, user=Depends(require_owner)):
    """Write the submitted values, then report on what is now configured.

    Returns the same shape as GET plus a `status` block, so the page can show
    green or red against each value without a second round trip.
    """
    submitted = body.model_dump(exclude_none=True)

    values: dict = {}
    ignored: list[str] = []
    for key, raw in submitted.items():
        field = next((f for f in st.EDITABLE_SETTINGS if f["key"] == key), None)
        if field is None:
            continue                          # not writable through this API
        text = str(raw).strip()

        # An environment variable wins in st.get(), so writing this to disk
        # would store a value the app then ignores — a save that appears to work
        # and does nothing. Refusing it, and saying which ones were refused, is
        # the only honest option.
        if os_env_set(key):
            ignored.append(key)
            continue

        if text == CLEAR_ME:
            values[key] = None                # None removes the key entirely
        elif field["secret"] and text == "":
            continue                          # blank secret = leave it alone
        else:
            values[key] = text

    if values:
        st.set_many(values)

    return {
        "ok": True,
        "saved": sorted(k for k in values),
        # Named, not counted. "2 settings were ignored" sends someone hunting.
        "ignored_environment": sorted(ignored),
        "values": st.all_settings(),
        # FORCED, not cached. A save is the one moment a cached answer is
        # actively misleading: the key just changed, so the previous result
        # describes the previous key.
        "status": check_all(refresh=True),
    }


def os_env_set(key: str) -> bool:
    """Is this value coming from the environment, where a save cannot reach it?"""
    return os.getenv(key) not in (None, "")


# --------------------------------------------------------------------------- #
# Status — what works, checked against the real services
# --------------------------------------------------------------------------- #

@settings_router.get("/status")
def get_status(refresh: bool = False, user=Depends(require_owner)):
    """Is each configured value actually usable?

    `refresh=false` (the default) lets the model catalog answer from its cache,
    so opening the page repeatedly costs nothing. `refresh=true` forces a live
    fetch, which is what the Re-check button uses — after fixing a key, a cached
    "rejected" answer is exactly the wrong thing to show.
    """
    return check_all(refresh=refresh)


def check_all(refresh: bool = False) -> dict:
    """One check per thing that can be wrong, each answering independently.

    Independent on purpose: a firm whose licence has lapsed but whose model key
    is fine needs to see exactly that, not one combined "settings invalid".
    """
    return {
        "model_access": _check_model_access(refresh=refresh),
        "res": _check_res(),
        "reporting": _check_reporting(),
    }


def _check_model_access(refresh: bool = False) -> dict:
    """Does the OpenRouter key work? Asks for the model list, which is free.

    A model list is the right test: it is the same call the dropdowns make, so a
    pass here means the pickers will populate. A test completion would cost
    money to tell us less.
    """
    if not st.get("PP_OPENROUTER_API_KEY"):
        return {"ok": False, "detail": "No model access has been supplied. Nothing that "
                                       "calls a model can run without it."}
    try:
        from app.services.model_catalog import fetch_catalog
        result = fetch_catalog("openrouter", force=refresh)
    except Exception as exc:                        # noqa: BLE001
        return {"ok": False, "detail": f"the model list could not be read ({exc})"}

    if result.get("error"):
        return {"ok": False, "detail": str(result["error"])}
    ids = result.get("ids")
    if not ids:
        return {"ok": False, "detail": "the provider returned no models, which "
                                       "usually means the key was rejected"}
    return {"ok": True, "detail": f"{len(ids)} models available"}


def _check_res() -> dict:
    """Can this installation get its kits?

    THE KIT SERVICE IS REQUIRED, NOT OPTIONAL. res_client still has a
    local-files path and it is still the right default in the code — but this
    product ships no local kits, so an unset PP_RES_URL means the app cannot
    fetch a kit at all. service_health() reports that case as "using local
    files" and then fails on a missing filename, which is true and useless: a
    firm cannot act on a filename. Checked here first, and named plainly.
    """
    if not st.get("PP_RES_URL"):
        return {"ok": False,
                "detail": "No resource service address is set. This installation "
                          "has no bundled resources, so extraction, review and SoA "
                          "cannot run until it is set."}
    if not st.get("PP_LICENCE_KEY"):
        return {"ok": False,
                "detail": "A resource service address is set but there is no licence "
                          "key, so resource downloads will be refused."}
    try:
        from app.services import res_client
        health = res_client.service_health()
    except Exception as exc:                        # noqa: BLE001
        return {"ok": False, "detail": f"the resource client could not be reached ({exc})"}

    if health.get("ok"):
        res = health.get("res") or {}
        return {"ok": True,
                "detail": f"all {len(res)} resources are readable from the resource service"}
    # Carry the per-kit reason through: "up but missing the SoA kit" and
    # "revoked key" need different phone calls.
    detail = health.get("detail") or ""
    for name, row in (health.get("res") or {}).items():
        if not row.get("ok"):
            detail = f"{name}: {row.get('error')}"
            break
    return {"ok": False, "detail": detail or "resources are not available"}


def _check_reporting() -> dict:
    """Usage reporting, from the telemetry module's own diagnosis."""
    try:
        from app.services import telemetry
        d = telemetry.diagnose()
    except Exception as exc:                        # noqa: BLE001
        return {"ok": False, "detail": f"reporting state unavailable ({exc})"}

    if not d.get("enabled"):
        failed = next((c for c in d["checks"] if c["ok"] is False), None)
        return {"ok": False, "off": True,
                "detail": failed["detail"] if failed else "reporting is off",
                "diagnosis": d}
    return {"ok": True, "detail": "reporting is on", "diagnosis": d}


@settings_router.post("/test-reporting")
def test_reporting(user=Depends(require_owner)):
    """Send a real heartbeat and one test event, and say where it got to.

    Its own endpoint rather than part of /status because it WRITES — a row on
    the dashboard — and because it is slow enough to want a button of its own
    rather than firing whenever a page loads.
    """
    from app.services import telemetry
    return telemetry.test_connection()


@settings_router.post("/refresh")
def refresh_settings(user=Depends(require_owner)):
    """Fetch the task models, provider pins and rates from the control plane now.

    THE ESCAPE HATCH. Settings arrive on hello(), which runs at startup, hourly,
    and — since the version now rides back on the event batch — within about
    thirty seconds of any activity. That covers the ordinary case. This covers
    the one that is not ordinary: a supplier on the phone who has just changed
    something and wants it applied THIS minute rather than explaining a wait to
    a firm mid-run.

    It is the same call the background thread makes, so there is nothing to get
    out of step. It reports which settings arrived rather than a bare "done",
    because "I pressed it and nothing looks different" is the next sentence
    otherwise, and an answer beats a shrug.
    """
    from app.services import telemetry
    from app.services import task_models
    try:
        telemetry.hello()
    except Exception as exc:                       # noqa: BLE001
        return {"ok": False,
                "detail": f"could not reach the control plane ({exc}). "
                          f"The current settings are unchanged."}
    summary = task_models.summary()
    return {"ok": True,
            "assigned": summary.get("assigned"),
            "tasks": summary.get("tasks"),
            "providers_pinned": summary.get("providers_pinned"),
            "config_version": str(st.get(telemetry.CONFIG_VERSION_KEY, "") or "")}


# --------------------------------------------------------------------------- #
# Where the app is reading from
# --------------------------------------------------------------------------- #

@settings_router.get("/install")
def get_install(user=Depends(require_owner)):
    """Facts about this installation that a support call always starts with."""
    from app.services import telemetry, fleet
    warning = st.check_data_location()
    return {
        "data_root": str(st.DATA_ROOT),
        "settings_file": str(st.SETTINGS_FILE),
        "app_version": telemetry.APP_VERSION,
        "install_id": st.get("PP_INSTALL_ID"),
        "firm_folder": st.get("PP_FIRM", "firm"),
        "teams": len(auth.list_teams()),
        # Usually None. When it is not, it is the most important thing on the
        # page: the app is reading a different folder from the one holding the
        # firm's cases.
        "data_warning": warning,
        # THE ANSWER TO "IS THIS THE NEW SCREEN?" Settings shows the version, but
        # a version proves nothing about the files beside it. These do: the build
        # id of the screens the server holds, whether the installed files still
        # match what was shipped, and which builds browsers are really running.
        "ui_build": fleet.ui_build(),
        "integrity": fleet.integrity(),
        "ui_seen": fleet.ui_seen(),
    }


# --------------------------------------------------------------------------- #
# Network names -- the extra addresses this app answers to
# --------------------------------------------------------------------------- #
#
# The app answers only to names this PC really has (core/security.py explains
# why: it is what stops a website "rebinding" its own name onto this PC). Every
# ordinary way in works without anything here -- localhost, any IP address, the
# PC's name, its full network name, and private names such as .local or .lan. A
# firm that gives the PC an internet-style name of its own (paraiq.firm.co.uk)
# adds it here.

_HOSTNAME = re.compile(r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
                       r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")


class NetworkNamesBody(BaseModel):
    names: str = Field("", max_length=2000)


def _network_state() -> dict:
    from app.core import security as _security
    raw = str(st.get("PP_ALLOWED_HOSTS", "") or "")
    with _security._names_lock:
        own = sorted(_security._own_names)
    return {"names": [n for n in re.split(r"[,\s]+", raw) if n],
            "this_pc": own}


@settings_router.get("/network")
def get_network(user=Depends(require_owner)):
    return _network_state()


@settings_router.post("/network")
def save_network(body: NetworkNamesBody, user=Depends(require_owner)):
    names = []
    for n in re.split(r"[,\s]+", body.names.strip().lower()):
        n = n.strip().rstrip(".")
        if not n:
            continue
        if "://" in n or "/" in n or ":" in n:
            raise HTTPException(400, f"“{n}” is not a name -- enter just the name, "
                                     "without http:// or a port")
        if not _HOSTNAME.match(n):
            raise HTTPException(400, f"“{n}” is not a valid network name")
        if n not in names:
            names.append(n)
    if len(names) > 20:
        raise HTTPException(400, "at most 20 names")
    if os_env_set("PP_ALLOWED_HOSTS"):
        raise HTTPException(409, "these names come from the .env file on the server, "
                                 "which takes priority -- change them there")
    st.set_many({"PP_ALLOWED_HOSTS": ", ".join(names) if names else None})
    return {"ok": True, **_network_state()}
