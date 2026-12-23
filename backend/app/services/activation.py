"""
Activation. A firm types ONE thing, and everything else arrives.

WHAT THIS REPLACES, AND WHY
The settings page used to ask a firm for five values: their firm name, an
OpenRouter key, a kit address, a licence key and a reporting address. Four of
those five are ours, not theirs. Handing them over created three problems that
had nothing to do with each other and one cause:

  * A LIVE CREDENTIAL WAS THEIRS TO CHOOSE. Whoever types the model key decides
    whose account pays. A firm could substitute their own and the billing this
    product depends on would quietly stop matching what was being used.
  * REPORTING WAS OPTIONAL, AND THE PAGE SAID SO. "Leave blank to switch
    reporting off entirely" was accurate. A firm that left it blank kept
    working and stopped being visible — which is how a comprehension run got
    discovered on an OpenRouter invoice rather than on the dashboard.
  * THE ROUTER WAS DISCLOSED. A field labelled "OpenRouter API key" tells a
    firm exactly which service sits behind the product.

All three are the same mistake: configuration that belongs to the supplier was
being stored on, and edited by, the licensee. It now lives on the control plane
and is fetched.

WHERE THE APP LOOKS — AND WHY NOTHING IS COMPILED IN
Nothing here hardcodes a control-plane address, and that is deliberate. An
address baked into a build is an address that cannot change: a different
Cloudflare account, a moved Worker, a new domain, and every installed copy is
pointed at somewhere that no longer answers, with no way to correct it except a
reinstall.

So the address is DATA, and it is discovered in three ways, in this order:

  1. FROM THE KEY ITSELF. A key reads pp1.<base64url(address)>.<secret>. The
     app that holds a key knows where to go, having never been told at build
     time. Issue keys carrying a new address and new installs simply use it.
  2. FROM WHAT WAS LEARNED LAST TIME. After a successful activation the
     address is stored, and every heartbeat can hand down a new one — which is
     how EXISTING installs are moved. A migration needs the old address to
     answer once, not forever.
  3. FROM AN OWNER, BY HAND. The last resort, when 1 and 2 have both failed
     because the old address stopped answering before anyone was moved. It
     exists so that "our control plane moved and some installs missed it"
     is a phone call, not a site visit.

A legacy pp_ key carries no address and relies on 2 or 3.
"""
from __future__ import annotations

from app.services import net
import base64
import logging
import platform
import re
import socket
from typing import Optional

import httpx

from app import channel as _channel
from app.core import settings as _settings

log = logging.getLogger("paraplanner.activation")

ACTIVATE_TIMEOUT = 20.0

# Written by a successful activation. Read by /auth/state to decide whether
# signup is allowed, and by the settings page to describe the installation.
FIRM_NAME = "PP_FIRM_NAME"
LICENCE_KEY = "PP_LICENCE_KEY"
RES_URL_KEY = "PP_RES_URL"
CONTROL_URL = "PP_CONTROL_URL"
MODEL_KEY = "PP_OPENROUTER_API_KEY"
ACTIVATED_AT = "PP_ACTIVATED_AT"
MACHINE_STATUS = "PP_MACHINE_STATUS"


# --------------------------------------------------------------------------- #
# Where to ask
# --------------------------------------------------------------------------- #

def control_url_from_key(key: str) -> Optional[str]:
    """Read the control-plane address out of a licence key, if it carries one.

    Returns None for anything that is not a pp1 key, including the older pp_
    format, which carried no address. None is not an error — it means "fall
    back to what is stored", which is exactly right for a key issued before
    this format existed.

    Never raises. A malformed key must produce "I could not read an address
    from this", not a stack trace on the one screen a firm can reach.
    """
    try:
        parts = str(key or "").split(".")
        if len(parts) != 3 or parts[0] != "pp1":
            return None
        raw = parts[1]
        # base64url without padding, as the Worker mints it. Restore the
        # padding rather than asking the Worker to send it: '=' in a key is an
        # invitation for something along the way to escape it.
        raw += "=" * (-len(raw) % 4)
        url = base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8")
        url = url.strip().rstrip("/")
        # Checked, not trusted. The address decides where a licence key is
        # sent, so a key that decodes to something other than an https endpoint
        # is a key that would post a credential somewhere unexamined.
        if not url.startswith("https://") and not url.startswith("http://"):
            return None
        return url
    except Exception:                               # noqa: BLE001
        return None


def _secure_address(url: str) -> bool:
    """https:// anywhere, or http:// to this PC only (a developer's own service)."""
    u = str(url or "").strip().lower()
    if u.startswith("https://"):
        return True
    m = re.match(r"^http://(\[[^\]]+\]|[^/:?#]+)", u)
    return bool(m) and m.group(1).strip("[]") in ("localhost", "127.0.0.1", "::1")


def resolve_control_url(key: str) -> Optional[str]:
    """The address to activate against: from the key, else from what we know."""
    return control_url_from_key(key) or (
        str(_settings.get(CONTROL_URL, "") or "").rstrip("/") or None)


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #

def is_activated() -> bool:
    """Has this installation been given a working configuration?

    Every part, not any part. A machine holding a licence key but no model key
    is not activated — it would sign a firm up, show them an app, and fail at
    the first thing they tried to do.
    """
    return all(bool(_settings.get(k)) for k in
               (LICENCE_KEY, RES_URL_KEY, CONTROL_URL, MODEL_KEY))


def state() -> dict:
    """What the sign-in screen and the settings page both need.

    Contains no secret and is safe to serve unauthenticated: a blank install
    has nobody to authenticate, and this is the screen that has to work before
    an account exists.
    """
    return {
        "activated": is_activated(),
        "firm": _settings.get(FIRM_NAME) or None,
        "machine_status": _settings.get(MACHINE_STATUS) or None,
        "activated_at": _settings.get(ACTIVATED_AT) or None,
        # So an owner can confirm which control plane this install is talking
        # to without being shown anything they could spend.
        "control_url": _settings.get(CONTROL_URL) or None,
        # Which app this is (live or demo). Not a secret; the screens use it to
        # say DEMO so the two are never mistaken for each other.
        "channel": _channel.current().channel,
        "channel_label": _channel.current().label,
    }


# --------------------------------------------------------------------------- #
# Activating
# --------------------------------------------------------------------------- #

def activate(licence_key: str, control_url: Optional[str] = None) -> dict:
    """Exchange a licence key for this firm's configuration.

    Returns a dict with `ok`, and on failure a `detail` written to be read by
    somebody who is not a developer — this runs on a screen with no other
    content, so the message it returns is the entire explanation available.

    NOTHING IS SAVED UNTIL EVERYTHING ARRIVES. A partial save leaves an install
    that looks configured and is not: the licence key present, the model key
    missing, and every run failing with an error the firm cannot act on.
    """
    licence_key = str(licence_key or "").strip()
    if not licence_key:
        return {"ok": False, "detail": "Enter the licence key you were sent."}

    url = (control_url or "").strip().rstrip("/") or resolve_control_url(licence_key)
    if not url:
        return {"ok": False,
                "detail": "This licence key does not say where to activate, and "
                          "this installation has not been told. Ask your "
                          "supplier for the activation address."}
    # THE LICENCE KEY IS A CREDENTIAL, SO IT GOES OVER HTTPS ONLY. An http://
    # address would send it, and receive the firm's configuration, in the clear
    # across every network in between. Plain http is allowed only to this PC
    # itself, which is what a developer's local control plane is.
    if not _secure_address(url):
        return {"ok": False,
                "detail": "The activation address must start with https://. "
                          "Check the address your supplier gave you."}

    from app.services import fingerprint as _fp
    from app.services import telemetry as _tel

    try:
        response = net.post(
            f"{url}/v1/activate",
            json={
                "install_id": _tel.install_id(),
                "app_version": _tel.APP_VERSION,
                # EXACTLY WHAT THE HEARTBEAT SENDS. registerMachine() reads
                # body.fingerprint first and the X-Machine header second;
                # matching the heartbeat's shape means activation and heartbeat
                # register the same machine as the same row, rather than the
                # same PC appearing twice and consuming two seats.
                **_fp.machine_facts(),
            },
            headers={
                "Authorization": f"Bearer {licence_key}",
                # Sent as well, because machineAllowed() on the kit path reads
                # the header rather than the body.
                "X-Machine": _fp.fingerprint(),
                "X-Hostname": _hostname(),
                "User-Agent": "paraplanner-app/1.0",
            },
            timeout=ACTIVATE_TIMEOUT,
        )
    except Exception as exc:                        # noqa: BLE001
        log.warning("activation could not reach %s: %s", url, exc)
        return {"ok": False,
                "detail": f"Could not reach the activation service at {url}. "
                          f"Check this machine's internet connection and try "
                          f"again."}

    if response.status_code in (401, 403):
        return {"ok": False,
                "detail": "That licence key was not accepted. Check it was "
                          "copied in full, and that it has not been revoked."}
    if response.status_code >= 500:
        return {"ok": False,
                "detail": "The activation service is currently unavailable. "
                          "This is at our end, not yours — please try again "
                          "shortly."}
    if response.status_code != 200:
        return {"ok": False,
                "detail": f"Activation was refused ({response.status_code})."}

    try:
        data = response.json()
    except Exception:                               # noqa: BLE001
        return {"ok": False, "detail": "The activation service sent a reply "
                                       "this version could not read."}

    # THE KEY GUARD. A live key typed into the demo app, or a demo key into a
    # client's live app, is refused here, BEFORE anything is saved and before the
    # pending branch below records a firm name. See app/channel.py.
    wrong = _channel.reply_mismatch(data)
    if wrong:
        log.warning("activation refused: reply is from the %s channel, this app is %s",
                    _channel.reply_channel(data), _channel.current().channel)
        return {"ok": False, "wrong_channel": True, "detail": wrong}

    firm = str(data.get("firm") or "").strip()
    status = str(data.get("status") or "").strip() or "unknown"
    config = data.get("config")

    if status != "active" or not config:
        # PENDING IS NOT A FAILURE, AND MUST NOT READ LIKE ONE. A new machine
        # is meant to arrive pending; somebody approves it in the control
        # panel. The firm name IS saved, because naming the firm that is
        # waiting is the whole value of the screen they are looking at, and it
        # is not a credential.
        if firm:
            _settings.set_many({FIRM_NAME: firm, MACHINE_STATUS: status})
        reason = data.get("reason") or "waiting for approval"
        if status == "pending":
            detail = (f"This computer has been registered{' for ' + firm if firm else ''} "
                      f"and is waiting to be approved. Nothing further is "
                      f"needed from you — try again once you have been told it "
                      f"is ready.")
        elif status == "blocked":
            detail = ("This computer has been blocked. Please contact your "
                      "supplier.")
        elif not config and data.get("configured") is False:
            # Approved, but the licence was issued without a model key. This is
            # OUR mistake, and saying so stops the firm hunting for something
            # they were never given.
            detail = ("This licence is approved but has not finished being set "
                      "up at our end. Please contact your supplier — there is "
                      "nothing to fix on this computer.")
        else:
            detail = f"Activation is not complete: {reason}."
        return {"ok": False, "pending": status == "pending", "status": status,
                "firm": firm or None, "detail": detail}

    model_key = str(config.get("openrouter_key") or "")
    res_url = str(config.get("res_url") or "").rstrip("/")
    new_control = str(config.get("control_url") or "").rstrip("/") or url

    missing = [name for name, value in
               (("model key", model_key), ("resource address", res_url)) if not value]
    if missing:
        return {"ok": False, "status": status, "firm": firm or None,
                "detail": ("This licence is approved but is missing its "
                           + " and ".join(missing) +
                           ". Please contact your supplier — there is nothing "
                           "to fix on this computer.")}

    # ONE WRITE. set_many() notifies the kit client, the model catalog and
    # telemetry as part of the save, so everything that caches configuration
    # picks this up without a restart — which on the machine the whole office
    # works through is the difference between "now" and "tomorrow".
    from datetime import datetime, timezone
    from app.services import lease as _lease
    import time as _time
    _settings.set_many({
        FIRM_NAME: firm,
        LICENCE_KEY: licence_key,
        RES_URL_KEY: res_url,
        CONTROL_URL: new_control,
        MODEL_KEY: model_key,
        MACHINE_STATUS: status,
        ACTIVATED_AT: datetime.now(timezone.utc).isoformat(timespec="seconds"),
        # THE LEASE STARTS OVER WITH THE LICENCE. The control plane has just said
        # this licence is active and this machine approved, so whatever verdict
        # the PREVIOUS licence left behind (paused, revoked, a stale timestamp)
        # no longer applies. Left in place, the lock screen's "I have a new
        # licence key" activated successfully and then reloaded straight back
        # into the old lock, because the next lease check was up to 12 hours
        # away: the key was accepted and nothing visibly changed.
        _lease.LEASE_STATUS: "active",
        _lease.LEASE_REASON: "",
        _lease.LEASE_OK_AT: _time.time(),
    })
    # WHICH MODEL RUNS WHICH TASK, adopted as part of the same activation. A
    # firm with no assignment falls back to built-in defaults rather than
    # failing — an older licence that predates this must keep working.
    try:
        from app.services import task_models
        task_models.apply_host_limits(config.get("host_limits"))
        task_models.apply(config.get("models"))
        task_models.apply_providers(config.get("model_providers"))
    except Exception:                               # noqa: BLE001
        log.warning("task model assignment could not be applied", exc_info=True)

    log.info("activated for %s against %s", firm, new_control)
    return {"ok": True, "firm": firm, "status": status,
            "detail": f"Activated for {firm}."}


def apply_addresses(control_url: Optional[str], res_url: Optional[str]) -> None:
    """Adopt addresses handed down by a heartbeat.

    HOW A LIVE INSTALL IS MOVED. The control plane changing account, domain or
    Worker would otherwise strand every machine already in the field: their key
    carries the OLD address and they have no reason to look anywhere else. A
    heartbeat that answers with a new address moves them, one machine at a
    time, with nobody visiting a site.

    Only ever called with values that arrived over an AUTHENTICATED heartbeat —
    the licence key had to be accepted before a reply was produced at all — so
    the address cannot be redirected by anything that does not already hold the
    firm's key.
    """
    changes = {}
    if control_url:
        clean = str(control_url).rstrip("/")
        if clean and clean != str(_settings.get(CONTROL_URL, "") or ""):
            changes[CONTROL_URL] = clean
    if res_url:
        clean = str(res_url).rstrip("/")
        if clean and clean != str(_settings.get(RES_URL_KEY, "") or ""):
            changes[RES_URL_KEY] = clean
    if changes:
        log.info("control plane moved us: %s", ", ".join(sorted(changes)))
        _settings.set_many(changes)


def apply_model_key(key: Optional[str]) -> bool:
    """Adopt a model key handed down by a heartbeat. True when it changed.

    WHY THIS EXISTS. The key used to arrive at activation and at no other time,
    so a firm whose OpenRouter key expired or was rotated stayed broken until
    somebody re-entered the licence key by hand — and every firm has its own key
    and its own expiry. The control plane now sends the firm's current key on
    each heartbeat to an approved machine, and this is where it lands.

    A BLANK OR ABSENT KEY NEVER CLEARS ONE. A control plane that has no key for
    this firm, an older Worker that does not send the field, or a failed read
    must leave a working key exactly where it is. Only a non-empty, single-token
    value replaces it; anything with whitespace in it is a paste accident, not a
    credential, and is refused rather than saved.

    The key itself is never logged.
    """
    clean = str(key or "").strip()
    if not clean or any(ch.isspace() for ch in clean):
        return False
    if clean == str(_settings.get(MODEL_KEY, "") or ""):
        return False
    _settings.set_many({MODEL_KEY: clean})
    log.info("model key updated by the control plane")
    return True


def _hostname() -> str:
    try:
        return socket.gethostname()[:120]
    except Exception:                               # noqa: BLE001
        return ""
