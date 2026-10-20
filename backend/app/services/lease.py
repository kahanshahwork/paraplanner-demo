"""The licence lease — how a revoked or paused firm stops being able to work.

THE PROBLEM THIS SOLVES
Before this file, is_activated() read local settings and nothing else. Once a
firm had activated, the app never asked the control plane anything again. Delete
that firm from the panel and their app carried on: they could sign in, open old
cases, and keep working indefinitely. The only thing that broke was downloading
new kits. There was no way to stop a firm that had stopped paying, short of
pulling the model key — which stops AI calls but leaves them signed in and
reading client files.

THE SHAPE OF THE ANSWER
A lease, not a switch. The app asks the control plane roughly every 12 hours
"am I still allowed?", and the answer is good for a while. Three outcomes:

  active   - carry on. The lease is renewed.
  paused   - lock now. Reversible from the panel; used for non-payment.
  revoked  - lock now. The firm was deleted.

WHY THERE IS A GRACE PERIOD
Because the honest failure mode of any phone-home is the network, not fraud. A
firm whose broadband dies has done nothing wrong, and locking them out of their
own client files during an outage would be a far worse day for them than a
non-paying firm getting three extra days is for us. So an unreachable control
plane does NOT lock the app. It locks only after GRACE_HOURS of continuous
failure — 72 hours by default, six consecutive missed checks.

WHY 12 HOURS AND NOT 15 MINUTES
Because this is not the emergency stop. The emergency stop is deleting the
firm's OpenRouter key, which halts every extraction, review, chat and SoA
instantly and needs no cooperation from their machine at all. The lease does the
tidier job — signing users out and closing the app — and for that, being
fast matters much less than never misfiring on a firm with a flaky router.

WHAT A LOCK ACTUALLY DOES, AND WHAT IT CANNOT DO
It makes current_user() fail, so every protected route 403s and the browser is
signed out. The app becomes unusable.

It does NOT delete anything on the firm's machine, and it cannot. Their cases
are ordinary files in ordinary folders on their own hard disk. Locking the app
stops the app serving them; it does not stop a person opening the folder. Any
claim that revocation destroys their data would be untrue, so the app does not
make it.
"""
from __future__ import annotations

from app.services import net
import logging
import threading
import time
from typing import Optional

import httpx

from app.core import settings as _settings

log = logging.getLogger("paraplanner.lease")

# --------------------------------------------------------------------------- #
# Settings keys
# --------------------------------------------------------------------------- #

LEASE_STATUS = "PP_LEASE_STATUS"          # active / paused / revoked / unknown
LEASE_REASON = "PP_LEASE_REASON"          # short text shown on the lock screen
LEASE_OK_AT = "PP_LEASE_OK_AT"            # epoch seconds of last GOOD answer
LEASE_GRACE_HOURS = "PP_LEASE_GRACE_HOURS"
LEASE_EVERY_HOURS = "PP_LEASE_EVERY_HOURS"

# Defaults. The control plane may override both per licence, so a firm with a
# genuinely awful connection can be given a longer rope without a new build.
DEFAULT_EVERY_HOURS = 12.0
DEFAULT_GRACE_HOURS = 72.0

CHECK_TIMEOUT = 20.0

_thread: Optional[threading.Thread] = None
_lock = threading.Lock()


# --------------------------------------------------------------------------- #
# Reading the current state
# --------------------------------------------------------------------------- #

def _hours(key: str, fallback: float) -> float:
    try:
        value = float(_settings.get(key) or 0)
    except (TypeError, ValueError):
        return fallback
    return value if value > 0 else fallback


def grace_hours() -> float:
    return _hours(LEASE_GRACE_HOURS, DEFAULT_GRACE_HOURS)


def every_hours() -> float:
    return _hours(LEASE_EVERY_HOURS, DEFAULT_EVERY_HOURS)


def _last_ok() -> float:
    try:
        return float(_settings.get(LEASE_OK_AT) or 0)
    except (TypeError, ValueError):
        return 0.0


def state() -> dict:
    """Everything the lock screen and the settings page need.

    Safe to serve to a locked-out user: it explains why they are locked and
    contains no secret.
    """
    status = str(_settings.get(LEASE_STATUS) or "unknown")
    reason = str(_settings.get(LEASE_REASON) or "")
    last = _last_ok()
    stale_for = (time.time() - last) / 3600.0 if last else None

    return {
        "status": status,
        "reason": reason,
        "locked": is_locked(),
        "last_contact_hours_ago": round(stale_for, 1) if stale_for is not None else None,
        "grace_hours": grace_hours(),
    }


def is_locked() -> bool:
    """Should the app refuse to work right now?

    Deliberately fails OPEN on 'unknown'. An install that has activated but has
    not yet completed its first lease check is not locked — otherwise every
    fresh install would be dead for its first twelve hours, and a firm's first
    experience of the product would be a lock screen.
    """
    status = str(_settings.get(LEASE_STATUS) or "unknown")

    if status in ("paused", "revoked"):
        return True

    last = _last_ok()
    if not last:
        # Never had a good answer. Fall back to activation time, so an install
        # that activated and then immediately lost its connection still gets
        # the full grace window rather than locking at once.
        try:
            last = float(_settings.get("PP_ACTIVATED_AT") or 0)
        except (TypeError, ValueError):
            last = 0.0
        if not last:
            return False

    return (time.time() - last) > (grace_hours() * 3600.0)


def lock_message() -> str:
    """What to tell the person. Never blames them for our billing."""
    status = str(_settings.get(LEASE_STATUS) or "unknown")
    reason = str(_settings.get(LEASE_REASON) or "").strip()

    if status == "revoked":
        return reason or ("This installation's licence has been withdrawn. "
                          "Please contact your supplier.")
    if status == "paused":
        return reason or ("This installation has been paused. Please contact "
                          "your supplier to restore access.")
    return ("This installation has not been able to reach its licence service "
            f"for over {int(grace_hours())} hours. Check this machine's "
            "internet connection — access returns automatically once contact "
            "is restored.")


# --------------------------------------------------------------------------- #
# Asking the control plane
# --------------------------------------------------------------------------- #

def check_now() -> dict:
    """One lease check. Returns the verdict; never raises.

    A FAILED CHECK IS NOT A LOCK. Anything short of a clear answer leaves
    LEASE_OK_AT untouched and lets the grace period do its work. Only the
    control plane explicitly saying paused or revoked locks the app, because
    only that is a decision rather than an accident.
    """
    from app.services import activation as _act
    from app.services import fingerprint as _fp
    from app.services import telemetry as _tel

    url = str(_settings.get("PP_CONTROL_URL") or "").rstrip("/")
    key = str(_settings.get("PP_LICENCE_KEY") or "")

    if not url or not key:
        return {"ok": False, "detail": "not activated"}

    try:
        response = net.post(
            f"{url}/v1/lease",
            json={"install_id": _tel.install_id(), **_fp.machine_facts()},
            headers={
                "Authorization": f"Bearer {key}",
                "X-Machine": _fp.fingerprint(),
                "User-Agent": "paraplanner-app/1.0",
            },
            timeout=CHECK_TIMEOUT,
        )
    except Exception as exc:                        # noqa: BLE001
        log.info("lease check could not reach %s: %s", url, exc)
        return {"ok": False, "detail": "unreachable"}

    # 401/403 mean the licence itself was rejected. That IS a decision, and the
    # only network-level answer trusted enough to lock on.
    if response.status_code in (401, 403):
        _settings.set_many({LEASE_STATUS: "revoked",
                            LEASE_REASON: "This licence was not accepted."})
        log.warning("lease check refused: licence rejected")
        return {"ok": True, "status": "revoked"}

    if response.status_code != 200:
        log.info("lease check returned %s", response.status_code)
        return {"ok": False, "detail": f"http {response.status_code}"}

    try:
        data = response.json()
    except Exception:                               # noqa: BLE001
        return {"ok": False, "detail": "unreadable reply"}

    # AN ANSWER FROM THE OTHER CHANNEL IS NOT A VERDICT. A live app talking to a
    # demo control plane (or the reverse) must neither lock nor renew on it.
    # See app/channel.py. It simply counts as a check that did not succeed.
    from app import channel as _channel
    if _channel.reply_mismatch(data):
        log.warning("lease reply ignored: it comes from the %s channel",
                    _channel.reply_channel(data))
        return {"ok": False, "detail": "wrong channel"}

    status = str(data.get("status") or "").strip().lower()
    if status not in ("active", "paused", "revoked"):
        return {"ok": False, "detail": f"unknown status {status!r}"}

    update = {
        LEASE_STATUS: status,
        LEASE_REASON: str(data.get("reason") or "")[:300],
    }
    # The control plane may retune the timings per licence.
    for field, setting in (("every_hours", LEASE_EVERY_HOURS),
                           ("grace_hours", LEASE_GRACE_HOURS)):
        try:
            value = float(data.get(field) or 0)
            if value > 0:
                update[setting] = value
        except (TypeError, ValueError):
            pass

    # ONLY 'active' RENEWS THE LEASE. A paused firm that later goes offline must
    # stay locked rather than quietly coming back when the grace window rolls.
    if status == "active":
        update[LEASE_OK_AT] = time.time()

    _settings.set_many(update)
    log.info("lease check: %s", status)
    return {"ok": True, "status": status}


# --------------------------------------------------------------------------- #
# The background loop
# --------------------------------------------------------------------------- #

def _loop() -> None:
    # A short first check rather than waiting twelve hours: a machine that was
    # revoked while switched off should find out shortly after being switched
    # back on, not at the end of the next working day.
    time.sleep(60)
    while True:
        try:
            check_now()
        except Exception as exc:                    # noqa: BLE001
            log.warning("lease loop error: %s", exc)
        time.sleep(max(600.0, every_hours() * 3600.0))


def start() -> None:
    """Begin checking. Safe to call more than once."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_loop, name="lease", daemon=True)
        _thread.start()
