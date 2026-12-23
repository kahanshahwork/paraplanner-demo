"""
Remote removal: an order is acted on only when it is genuinely signed, genuinely
for THIS machine, THIS install, THIS channel, and not expired.

    python tests/removal_test.py

WHAT THIS GUARDS
  * A forged order (wrong key, or any byte of the signed text changed) is
    rejected before its contents are even looked at.
  * An order that is correctly signed but names another machine, another
    install, another channel, or has expired, is rejected just as surely —
    a signature proves who made the order, not that it applies here.
  * Nothing is EVER acted on when the channel has no removal_pubkey, or when
    this install is not connected to a supplier at all.
  * The Windows action (killing and uninstalling) is reached only on a fully
    accepted order, and is reached through one seam (`_do_remove`), which is
    what this suite replaces to stay off a real PC's files. That action
    itself is Windows-only and is NOT proven here — see services/removal.py.

Run in a private data root; the network is replaced throughout.
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
import time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="pp-removal-test-")
os.environ["PP_DATA_ROOT"] = _TMP

HERE = Path(__file__).resolve().parent
import json as _json                                               # noqa: E402

_CHANNEL_FILE = Path(_TMP) / "channel.json"
_BASE = _json.loads((HERE / "channel.live.json").read_text(encoding="utf-8"))


def _write_channel(pubkey_hex: str) -> None:
    data = dict(_BASE)
    data["removal_pubkey"] = pubkey_hex
    _CHANNEL_FILE.write_text(_json.dumps(data), encoding="utf-8")


_write_channel("")  # start with the feature off; individual tests turn it on
os.environ["PP_CHANNEL_FILE"] = str(_CHANNEL_FILE)

import _paths  # noqa: F401,E402

import app.core.settings as _boot                                  # noqa: E402,F401

for _n in ("PP_LICENCE_KEY", "PP_RES_URL", "PP_CONTROL_URL", "PP_OPENROUTER_API_KEY",
           "PP_FIRM_NAME", "PP_INSTALL_ID"):
    os.environ.pop(_n, None)

from cryptography.hazmat.primitives.asymmetric.ed25519 import (   # noqa: E402
    Ed25519PrivateKey, Ed25519PublicKey)

from app import channel                                            # noqa: E402
from app.core import settings as S                                 # noqa: E402
from app.services import removal, telemetry, fingerprint as _fp    # noqa: E402

if not str(S.DATA_ROOT).startswith(_TMP):
    raise SystemExit(f"REFUSING TO RUN: data root is {S.DATA_ROOT}, not {_TMP}")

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


# --------------------------------------------------------------------------- #
# A real keypair standing in for the admin panel's, and one impostor
# --------------------------------------------------------------------------- #

PRIV = Ed25519PrivateKey.generate()
PUB_HEX = PRIV.public_key().public_bytes_raw().hex()
OTHER_PRIV = Ed25519PrivateKey.generate()  # signs like a different admin panel entirely

FP = "mac_" + "a" * 20
IID = "ins_test0001"

_fp.fingerprint = lambda: FP                                        # type: ignore[assignment]
telemetry.install_id = lambda: IID                                  # type: ignore[assignment]


def make(signer=PRIV, **over):
    order = {"v": 1, "kind": "remove", "id": "rm_test0001", "fp": FP, "iid": IID,
              "ch": "live", "exp": int(time.time()) + 86400}
    order.update(over)
    payload = json.dumps(order, separators=(",", ":"), sort_keys=True)
    sig = base64.b64encode(signer.sign(payload.encode("utf-8"))).decode("ascii")
    return payload, sig, order


REMOVE_CALLS = []
DONE_CALLS = []


def fake_do_remove(app_dir):
    REMOVE_CALLS.append(app_dir)


removal._do_remove = fake_do_remove                                 # type: ignore[assignment]

_control_reply = {"status": 200, "removal": "UNSET"}
_control_raises: Exception | None = None


def fake_control_post(path, body=None, timeout=15):
    if path == "/v1/removal/done":
        DONE_CALLS.append(dict(body or {}))
        return 200, {"ok": True}
    if _control_raises is not None:
        raise _control_raises
    return _control_reply["status"], {"ok": True, "removal": _control_reply["removal"]}


telemetry.control_post = fake_control_post                          # type: ignore[assignment]


def _use_channel(pubkey_hex: str) -> None:
    """Write the channel file and wait until the app reads that key back. On a Windows
    runner the read straight after a write has returned the blank built-in default."""
    for _ in range(50):
        _write_channel(pubkey_hex)
        channel.reset_for_tests()
        if channel.current().removal_pubkey == pubkey_hex:
            return
        time.sleep(0.1)
    raise SystemExit("the test's channel file was never read back")


def reset(connected=True, status=200, removal="UNSET", raises=None):
    global _control_raises
    REMOVE_CALLS.clear()
    DONE_CALLS.clear()
    _control_reply["status"] = status
    _control_reply["removal"] = removal
    _control_raises = raises
    telemetry._settings.set_many({  # noqa: SLF001
        "PP_CONTROL_URL": "https://control.example" if connected else "",
        "PP_LICENCE_KEY": "pp1.test.key" if connected else "",
    })


def notice_text() -> str:
    p = S.DATA_ROOT / removal.NOTICE_NAME
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def clear_notice() -> None:
    p = S.DATA_ROOT / removal.NOTICE_NAME
    if p.is_file():
        p.unlink()


# --------------------------------------------------------------------------- #
print("\nnothing happens until the channel is given a key")
# --------------------------------------------------------------------------- #

_use_channel("")
reset(connected=True, removal=None)
r = removal.check_once()
check("the feature says it is off", r["detail"].startswith("off (no removal_pubkey"), True, r["detail"])
check("it never even asks the supplier", len(DONE_CALLS) == 0)
check("no Windows action is reached", REMOVE_CALLS == [])

# --------------------------------------------------------------------------- #
print("\nnor until this install is connected to a supplier")
# --------------------------------------------------------------------------- #

_use_channel(PUB_HEX)
reset(connected=False, removal=None)
r = removal.check_once()
check("it says it is not connected", r["detail"].startswith("off (not connected"), True, r["detail"])
check("no Windows action is reached", REMOVE_CALLS == [])

# --------------------------------------------------------------------------- #
print("\na well-formed, correctly signed order is carried out")
# --------------------------------------------------------------------------- #

_use_channel(PUB_HEX)
payload, sig, order = make()
clear_notice()
reset(connected=True, removal={"payload": payload, "sig": sig})
r = removal.check_once()
check("the order is carried out", r["detail"] == f"order {order['id']} carried out", True, r["detail"])
check("the Windows action ran exactly once", len(REMOVE_CALLS) == 1, True, str(REMOVE_CALLS))
check("the supplier is told it was done, with the right order id",
      DONE_CALLS == [{"fingerprint": FP, "id": order["id"]}], True, str(DONE_CALLS))
check("a notice is left in the data folder naming the order",
      order["id"] in notice_text() and "clients, cases and documents are exactly as they were" in notice_text())

# --------------------------------------------------------------------------- #
print("\nnothing waiting is simply nothing waiting")
# --------------------------------------------------------------------------- #

reset(connected=True, removal=None)
r = removal.check_once()
check("nothing waiting", r["detail"] == "nothing waiting")
check("no Windows action", REMOVE_CALLS == [])


def expect_rejected(name, contains, **make_kwargs):
    payload, sig, order = make(**make_kwargs)
    reset(connected=True, removal={"payload": payload, "sig": sig})
    r = removal.check_once()
    check(name, r["detail"].startswith("rejected:") and contains in r["detail"], True, r["detail"])
    check(name + " — no Windows action reached", REMOVE_CALLS == [])
    check(name + " — the supplier is not told anything was done", DONE_CALLS == [])


# --------------------------------------------------------------------------- #
print("\na forged order is rejected before its contents are even read")
# --------------------------------------------------------------------------- #

p2, s2, _ = make(signer=OTHER_PRIV)
reset(connected=True, removal={"payload": p2, "sig": s2})
r = removal.check_once()
check("signed by a different key: rejected", r["detail"].startswith("rejected:") and "signature" in r["detail"], True, r["detail"])
check("no Windows action reached", REMOVE_CALLS == [])

p3, s3, _ = make()
tampered = p3[:-2] + ("11" if p3[-2:] != "11" else "22")
reset(connected=True, removal={"payload": tampered, "sig": s3})
r = removal.check_once()
check("one changed byte: rejected", r["detail"].startswith("rejected:"), True, r["detail"])
check("no Windows action reached", REMOVE_CALLS == [])

reset(connected=True, removal={"payload": "{not json", "sig": base64.b64encode(PRIV.sign(b"{not json")).decode()})
r = removal.check_once()
check("a validly signed non-order (not JSON) is rejected", r["detail"].startswith("rejected:") and "JSON" in r["detail"], True, r["detail"])

reset(connected=True, removal={"payload": payload, "sig": "not-base64!!"})
r = removal.check_once()
check("a malformed signature is rejected", r["detail"].startswith("rejected:"), True, r["detail"])

# --------------------------------------------------------------------------- #
print("\na genuine signature proves who signed it, not that it applies here")
# --------------------------------------------------------------------------- #

expect_rejected("a different channel's order", "channel", ch="demo")
expect_rejected("an order for a different machine", "different machine", fp="mac_" + "b" * 20)
expect_rejected("an order for a different installation", "different installation", iid="ins_other")
expect_rejected("an unknown order kind", "unknown order kind", kind="update")
expect_rejected("an unknown schema version", "unknown order version", v=2)
expect_rejected("an expired order", "expired", exp=int(time.time()) - 2 * removal.CLOCK_SLACK_S)

# --------------------------------------------------------------------------- #
print("\na little clock slack is allowed, not an open door")
# --------------------------------------------------------------------------- #

payload, sig, order = make(exp=int(time.time()) - 100)  # just expired by this PC's own clock
reset(connected=True, removal={"payload": payload, "sig": sig})
r = removal.check_once()
check("barely past its own expiry still goes through (clock slack)",
      r["detail"] == f"order {order['id']} carried out", True, r["detail"])
check("…but acting on it only once", len(REMOVE_CALLS) == 1)

# --------------------------------------------------------------------------- #
print("\nan iid is optional on the order itself (an old order format), but when given it must match")
# --------------------------------------------------------------------------- #

payload, sig, order = make(iid="")
reset(connected=True, removal={"payload": payload, "sig": sig})
r = removal.check_once()
check("a blank iid does not block an otherwise good order",
      r["detail"] == f"order {order['id']} carried out", True, r["detail"])

# --------------------------------------------------------------------------- #
print("\nthe Worker itself misbehaving does not crash the poll")
# --------------------------------------------------------------------------- #

reset(connected=True, status=500, removal=None)
r = removal.check_once()
check("a bad HTTP status is reported, not raised", r["detail"].startswith("unexpected reply"), True, r["detail"])
check("no Windows action", REMOVE_CALLS == [])

reset(connected=True, raises=RuntimeError("network is down"))
r = removal.check_once()
check("a network error is reported, not raised", "could not ask" in r["detail"] and "network is down" in r["detail"], True, r["detail"])
check("no Windows action", REMOVE_CALLS == [])

# --------------------------------------------------------------------------- #
print("\nstatus() reflects the last check")
# --------------------------------------------------------------------------- #

check("status() matches the return of the last check_once()", removal.status()["detail"] == r["detail"])

print(f"\n{PASS} passed, {FAIL} failed")
# os._exit, not sys.exit: every check has already run and been printed. On some
# Python 3.12 builds the interpreter's own shutdown crashed here (a native library
# tearing down after the last check), which made preflight report a suite whose 43
# checks had all passed as "crashed". Skipping shutdown changes nothing the suite
# tests. Seen on Linux in the 0.7.22 work, with old and new library versions alike.
import sys
sys.stdout.flush()
sys.stderr.flush()
os._exit(1 if FAIL else 0)
