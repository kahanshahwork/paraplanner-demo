#!/usr/bin/env python3
"""Tests for the licence lease, the lock it produces, and version consistency.

RUN AGAINST A TEMP DATA ROOT, NEVER THE REAL ONE.
Imports happen FIRST and the environment is cleared SECOND. That ordering is
not cosmetic: app.core.settings calls load_dotenv() at import time, so clearing
the environment before importing lets the .env file put every value straight
back — and an earlier suite in this repo did exactly that, ran against the live
control plane with the real licence key, and left five stray install rows in
production.

    python tests/lease_test.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

# ---- 1. Point at a temp root BEFORE the settings module reads anything ----
_TMP = tempfile.mkdtemp(prefix="lease-test-")
os.environ["PP_DATA_ROOT"] = _TMP

import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

# ---- 2. Import, THEN clear anything the .env may have restored ----
from app.core import settings as _settings          # noqa: E402
from app.services import lease                      # noqa: E402
from app import version as _version                 # noqa: E402

_CLEARED = []
for _k in ("PP_CONTROL_URL", "PP_KIT_API_KEY", "PP_KIT_API_URL",
           "PP_OPENROUTER_API_KEY"):
    if os.environ.pop(_k, None) is not None:
        _CLEARED.append(_k)
if _CLEARED:
    print("  cleared from environment: " + ", ".join(_CLEARED))

if _settings.DATA_ROOT != Path(_TMP):
    sys.exit(f"REFUSING TO RUN: data root is {_settings.DATA_ROOT}, not {_TMP}")

PASS = FAIL = 0
HOUR = 3600.0


def check(name: str, got, want) -> None:
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}")


def reset(**overrides) -> None:
    """Put the lease into a known state."""
    base = {
        lease.LEASE_STATUS: "active",
        lease.LEASE_REASON: "",
        lease.LEASE_OK_AT: time.time(),
        lease.LEASE_GRACE_HOURS: 72.0,
        lease.LEASE_EVERY_HOURS: 12.0,
        "PP_ACTIVATED_AT": time.time(),
    }
    base.update(overrides)
    _settings.set_many(base)


# --------------------------------------------------------------------------- #
print("\nA verdict from the control plane locks the app")
# --------------------------------------------------------------------------- #

reset()
check("active licence is not locked", lease.is_locked(), False)

reset(**{lease.LEASE_STATUS: "paused"})
check("paused locks immediately", lease.is_locked(), True)

reset(**{lease.LEASE_STATUS: "revoked"})
check("revoked locks immediately", lease.is_locked(), True)

# Paused must stay locked even with a perfectly fresh lease timestamp — the
# timestamp is about reachability, not permission.
reset(**{lease.LEASE_STATUS: "paused", lease.LEASE_OK_AT: time.time()})
check("paused ignores a fresh timestamp", lease.is_locked(), True)


# --------------------------------------------------------------------------- #
print("\nAn unreachable control plane does NOT lock until the grace runs out")
# --------------------------------------------------------------------------- #

now = time.time()

reset(**{lease.LEASE_OK_AT: now - 23 * HOUR})
check("silent for 23h still works", lease.is_locked(), False)

reset(**{lease.LEASE_OK_AT: now - 71 * HOUR})
check("silent for 71h still works", lease.is_locked(), False)

reset(**{lease.LEASE_OK_AT: now - 73 * HOUR})
check("silent for 73h locks", lease.is_locked(), True)

# The whole point of the grace period: a working day of downtime must not cost
# a firm access to its own case files.
reset(**{lease.LEASE_OK_AT: now - 25 * HOUR})
check("a full day offline does not lock", lease.is_locked(), False)


# --------------------------------------------------------------------------- #
print("\nA fresh install is not locked before its first check")
# --------------------------------------------------------------------------- #

reset(**{lease.LEASE_STATUS: "unknown", lease.LEASE_OK_AT: 0.0,
         "PP_ACTIVATED_AT": time.time()})
check("just activated, never checked", lease.is_locked(), False)

# Activated three days ago and never once reached us: that is beyond grace.
reset(**{lease.LEASE_STATUS: "unknown", lease.LEASE_OK_AT: 0.0,
         "PP_ACTIVATED_AT": time.time() - 80 * HOUR})
check("activated 80h ago, never reached us", lease.is_locked(), True)


# --------------------------------------------------------------------------- #
print("\nPer-licence timings are honoured")
# --------------------------------------------------------------------------- #

reset(**{lease.LEASE_GRACE_HOURS: 12.0, lease.LEASE_OK_AT: now - 20 * HOUR})
check("a tightened 12h grace locks at 20h", lease.is_locked(), True)

reset(**{lease.LEASE_GRACE_HOURS: 240.0, lease.LEASE_OK_AT: now - 100 * HOUR})
check("a loosened 240h grace still works at 100h", lease.is_locked(), False)

reset(**{lease.LEASE_GRACE_HOURS: 0.0})
check("a zero grace falls back to the default", lease.grace_hours(), 72.0)

reset(**{lease.LEASE_GRACE_HOURS: "nonsense"})
check("unparseable grace falls back", lease.grace_hours(), 72.0)


# --------------------------------------------------------------------------- #
print("\nThe lock message explains itself without blaming the firm")
# --------------------------------------------------------------------------- #

reset(**{lease.LEASE_STATUS: "revoked", lease.LEASE_REASON: ""})
check("revoked message mentions the supplier",
      "supplier" in lease.lock_message().lower(), True)

reset(**{lease.LEASE_STATUS: "paused", lease.LEASE_REASON: "Invoice 42 unpaid."})
check("a supplied reason is used", lease.lock_message(), "Invoice 42 unpaid.")

reset(**{lease.LEASE_STATUS: "unknown", lease.LEASE_OK_AT: now - 90 * HOUR})
check("an offline lock blames the connection",
      "internet" in lease.lock_message().lower(), True)


# --------------------------------------------------------------------------- #
print("\ncheck_now() never raises and never locks on a network failure")
# --------------------------------------------------------------------------- #

reset()
_settings.set_many({"PP_CONTROL_URL": "", "PP_KIT_API_KEY": ""})
result = lease.check_now()
check("no control url is a soft failure", result.get("ok"), False)
check("and does not lock", lease.is_locked(), False)

reset()
_settings.set_many({"PP_CONTROL_URL": "http://127.0.0.1:9",
                    "PP_KIT_API_KEY": "pp1.test.test"})
result = lease.check_now()
check("an unreachable host is a soft failure", result.get("ok"), False)
check("and still does not lock", lease.is_locked(), False)
check("and leaves the last good time alone",
      lease.state()["status"], "active")


# --------------------------------------------------------------------------- #
print("\nThe version is stated once, and the app reports that one")
# --------------------------------------------------------------------------- #

from app.services import telemetry as _tel          # noqa: E402
from app.services import fingerprint as _fp         # noqa: E402

check("telemetry re-exports the one version",
      _tel.APP_VERSION, _version.APP_VERSION)
check("machine_facts carries the version",
      _fp.machine_facts().get("app_version"), _version.APP_VERSION)

# The installer's version is NOT checked here. installer/version_test.py owns that
# comparison, and preflight.py runs it; a second copy in this file only broke when
# the file moved folders.

# --------------------------------------------------------------------------- #
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
