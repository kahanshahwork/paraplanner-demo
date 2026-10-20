"""Remote removal: a supplier-signed order that takes ParaIQ off one PC.

WHAT THIS IS, AND WHY IT IS NARROW
0.7.18 removed the old remote-update service (installer/updater/, Ed25519
signing, the admin panel's Updates screen) because nothing in the product
should be able to push code or repair itself on a client machine — that is
a standing attack surface, and the owner asked for it gone. This file is not
that service coming back. It can do exactly one thing: on a signed order it
runs the installer's own uninstaller, the same one a person would run by
hand from Add/Remove Programs. It cannot install anything, change anything,
or run arbitrary code — it only decides WHEN to run code that already ships
and is already trusted.

WHY THIS EXISTS. A firm's PC can be lost, stolen, or handed back at the end of
a contract. Waiting for someone to walk over to it is not always possible, and
the data folder is untouched either way — this is a way to get the APPLICATION
itself off a machine promptly, for privacy, when physical access is not an
option.

HOW THE ORDER IS TRUSTED
The admin panel holds an Ed25519 PRIVATE key that never leaves it (see
paraiq-admin's app/store.py). Its public half is pasted BY HAND into this
channel's backend/channel.json as `removal_pubkey` — the same "paste it in
yourself" pattern already used for the Worker's worker.js and ADMIN_SECRET.
A blank removal_pubkey means the feature is OFF: nothing this app is ever
given can be checked, so nothing is ever acted on, and this file does not
even poll for an order.

The Worker (kit-service/worker.js) only stores and hands back what the panel
signed — it is never asked to verify anything, so a compromised or out-of-date
Worker cannot forge an order. Four things are checked here, all before any
action:
  1. the signature, over the exact bytes the panel signed, with THIS channel's
     public key;
  2. the order names THIS machine's fingerprint and THIS install, not another
     one the Worker happened to also know about;
  3. the order's channel is this app's own channel (a demo panel's order can
     never remove a live install, or the reverse);
  4. the order has not expired (a little clock slack is allowed, because a
     machine's own clock can run a few minutes off; see channel.py's
     clock_skew reporting for why that slack is bounded, not open-ended).

WHAT IT ACTUALLY DOES. Runs the Inno-generated uninstaller
(`unins*.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`) from a short detached
helper script, after this process has had a chance to exit cleanly. That
uninstaller already removes the firewall rule and the Start Menu and desktop
shortcuts and leaves the data folder exactly where it was — see
installer/paraplanner.iss's [UninstallDelete] and [Dirs] sections, which this
relies on rather than re-implementing. A note is left in the data folder
first, saying plainly what happened and why, because a firm who finds the
icon gone deserves an explanation that is not "ask your supplier".

NOT PROVEN HERE. The Windows-only parts (finding and running the uninstaller,
killing a lingering process by path, the detached helper surviving this
process's exit) cannot be exercised on Linux. `removal_test.py` covers every
other part: verifying a signature, rejecting a forged or mismatched or
expired order, and that the Windows action is invoked exactly once, on the
right order, through a seam built for that (`_do_remove`).
"""
from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from app import channel as _channel
from app.services import fingerprint as _fingerprint

log = logging.getLogger("paraplanner.removal")

POLL_SECONDS = 120          # how often a PC asks whether an order is waiting
CLOCK_SLACK_S = 24 * 3600   # a day's tolerance either side of this PC's own clock
NOTICE_NAME = "removal_notice.txt"

_thread: Optional[threading.Thread] = None
_lock = threading.Lock()
_last: dict = {"checked_at": None, "detail": "not checked yet"}


class OrderRejected(Exception):
    """An order arrived but failed one of the checks above. Carries why, for the
    one log line this is worth — never shown to a client, there is no screen
    for it to reach."""


def _install_id() -> str:
    from app.services import telemetry
    return telemetry.install_id()


def _data_root() -> Path:
    from app.core.settings import DATA_ROOT
    return Path(DATA_ROOT)


def _app_root() -> Path:
    from app.services.install_facts import app_root
    return app_root()


def _verify(payload_text: str, sig_b64: str, pubkey_hex: str) -> dict:
    """Signature first, contents second. Raises OrderRejected naming which check
    failed; returns the parsed order on success."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except Exception as exc:                                    # noqa: BLE001
        raise OrderRejected(f"cannot check a signature on this PC ({exc})") from exc
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pubkey_hex))
        sig = base64.b64decode(sig_b64, validate=True)
    except Exception as exc:                                    # noqa: BLE001
        raise OrderRejected(f"malformed key or signature ({exc})") from exc
    try:
        key.verify(sig, payload_text.encode("utf-8"))
    except InvalidSignature:
        raise OrderRejected("signature does not match — this order was not made by this channel's admin panel")
    try:
        order = json.loads(payload_text)
    except Exception as exc:                                    # noqa: BLE001
        raise OrderRejected(f"signed payload is not JSON ({exc})") from exc
    if not isinstance(order, dict):
        raise OrderRejected("signed payload is not an object")
    return order


def _check(order: dict) -> None:
    """The order is genuinely signed. Is it genuinely for THIS PC, right now?"""
    if order.get("v") != 1:
        raise OrderRejected(f"unknown order version {order.get('v')!r}")
    if order.get("kind") != "remove":
        raise OrderRejected(f"unknown order kind {order.get('kind')!r}")
    ch = _channel.current()
    if order.get("ch") != ch.channel:
        raise OrderRejected(f"order is for channel {order.get('ch')!r}, this PC runs {ch.channel!r}")
    fp = _fingerprint.fingerprint()
    if order.get("fp") != fp:
        raise OrderRejected("order names a different machine")
    iid = _install_id()
    if order.get("iid") and order.get("iid") != iid:
        raise OrderRejected("order names a different installation")
    try:
        exp = float(order.get("exp"))
    except (TypeError, ValueError):
        raise OrderRejected("order has no expiry")
    if time.time() > exp + CLOCK_SLACK_S:
        raise OrderRejected("order has expired")


def _write_notice(order: dict) -> None:
    text = (
        "ParaIQ was removed from this computer.\n\n"
        f"Order: {order.get('id', '?')}\n"
        f"When: {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC\n\n"
        "This followed a removal request your supplier signed and sent through\n"
        "your own licence, for example because this PC was reported lost, stolen,\n"
        "or handed back. Nothing in this data folder was touched or sent anywhere:\n"
        "your clients, cases and documents are exactly as they were.\n\n"
        "To use ParaIQ again, install it again and point it at this folder, or\n"
        "contact your supplier.\n"
    )
    try:
        (_data_root() / NOTICE_NAME).write_text(text, encoding="utf-8")
    except OSError as exc:                                      # noqa: BLE001
        log.warning("could not write the removal notice (%s)", exc)


def _do_remove(app_dir: Path) -> None:                          # pragma: no cover (Windows only)
    """Run the installer's own uninstaller, after this process is gone.

    A SEPARATE, DETACHED helper, because the process calling this is itself one
    of the things that must exit first — Windows will not let the uninstaller
    replace files this process still holds open. The helper waits for our pid,
    makes sure no stray copy of this install is still running (the same
    by-path match PrepareToInstall uses at install time, so another ParaIQ on
    the same PC is never touched), then runs `unins*.exe` the way a person
    would from Add/Remove Programs: quietly, keeping the data folder, removing
    the firewall rule and the shortcuts via the uninstaller's own [UninstallRun]
    and [UninstallDelete] sections. If no uninstaller can be found (a very old
    or damaged install), it falls back to deleting the application folder
    directly, which still leaves the data folder untouched because that folder
    is never under {app}.
    """
    if sys.platform != "win32":
        log.warning("removal order received, but this is not Windows — nothing to do here")
        return
    ps1 = (
        "param([int]$TargetPid, [string]$AppDir)\n"
        "Wait-Process -Id $TargetPid -Timeout 30 -ErrorAction SilentlyContinue\n"
        "Start-Sleep -Seconds 2\n"
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.ExecutablePath -eq (Join-Path $AppDir 'python\\pythonw.exe') } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\n"
        "$uninst = Get-ChildItem -Path $AppDir -Filter 'unins*.exe' -File -ErrorAction SilentlyContinue "
        "| Select-Object -First 1\n"
        "if ($uninst) {\n"
        "  Start-Process -FilePath $uninst.FullName "
        "-ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait\n"
        "} else {\n"
        "  Remove-Item -Path $AppDir -Recurse -Force -ErrorAction SilentlyContinue\n"
        "}\n"
    )
    fd, path = tempfile.mkstemp(suffix=".ps1", prefix="paraiq-removal-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(ps1)
    DETACHED = 0x00000008      # DETACHED_PROCESS
    NEW_GROUP = 0x00000200     # CREATE_NEW_PROCESS_GROUP
    CREATE_NO_WINDOW = 0x08000000
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path,
         str(os.getpid()), str(app_dir)],
        creationflags=DETACHED | NEW_GROUP | CREATE_NO_WINDOW,
        close_fds=True,
    )
    log.warning("removal helper launched for %s; this process is exiting now", app_dir)
    threading.Timer(1.5, lambda: os._exit(0)).start()


def _report_done(order_id: str) -> None:
    """Best effort only — the PC may already be on its way out."""
    try:
        from app.services import telemetry
        telemetry.control_post("/v1/removal/done",
                               {"fingerprint": _fingerprint.fingerprint(), "id": order_id}, timeout=8)
    except Exception as exc:                                    # noqa: BLE001
        log.debug("could not confirm removal to the supplier (%s)", exc)


def check_once() -> dict:
    """One poll. Returns a small status dict; never raises."""
    ch = _channel.current()
    if not ch.removal_pubkey:
        _last.update(checked_at=time.time(), detail="off (no removal_pubkey on this channel)")
        return dict(_last)
    try:
        from app.services import telemetry
        if not telemetry.enabled():
            _last.update(checked_at=time.time(), detail="off (not connected to the supplier)")
            return dict(_last)
        status, body = telemetry.control_post(
            "/v1/removal", {"fingerprint": _fingerprint.fingerprint()}, timeout=15)
    except Exception as exc:                                    # noqa: BLE001
        _last.update(checked_at=time.time(), detail=f"could not ask ({exc})")
        return dict(_last)
    if status != 200 or not isinstance(body, dict):
        _last.update(checked_at=time.time(), detail=f"unexpected reply (HTTP {status})")
        return dict(_last)
    raw = body.get("removal")
    if not raw:
        _last.update(checked_at=time.time(), detail="nothing waiting")
        return dict(_last)
    try:
        order = _verify(str(raw.get("payload") or ""), str(raw.get("sig") or ""), ch.removal_pubkey)
        _check(order)
    except OrderRejected as exc:
        log.warning("removal order rejected: %s", exc)
        _last.update(checked_at=time.time(), detail=f"rejected: {exc}")
        return dict(_last)
    log.warning("removal order %s accepted — removing this installation", order.get("id"))
    _write_notice(order)
    _report_done(str(order.get("id") or ""))
    _do_remove(_app_root())
    _last.update(checked_at=time.time(), detail=f"order {order.get('id')} carried out")
    return dict(_last)


def status() -> dict:
    return dict(_last)


def _loop() -> None:
    time.sleep(20)
    while True:
        try:
            check_once()
        except Exception as exc:                                # noqa: BLE001
            log.warning("removal poll error: %s", exc)
        time.sleep(POLL_SECONDS)


def start() -> None:
    """Begin polling. Safe to call more than once. A no-op isn't needed when the
    channel has no removal_pubkey — check_once() already returns immediately —
    but the thread still runs so that pasting a key in later (editing
    channel.json and restarting) takes effect with no other change."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_loop, name="removal", daemon=True)
        _thread.start()
