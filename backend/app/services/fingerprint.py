"""
Identifying the MACHINE, not the installation.

WHY install_id IS NOT ENOUGH. It is generated once and written to
settings.json. Copy that folder to a second PC and both report the same id, so
two machines look like one. Delete it and one machine looks like two. It
answers "which installation is this" and cannot answer "how many machines is
this licence on" — which is the question that matters when a key has been
shared.

WHAT THIS IS, HONESTLY. A stable hash of things that belong to the hardware and
the Windows installation. It is not tamper-proof: somebody determined can spoof
any of it. It is not meant to stop that person. It is meant to make ordinary
sharing — a firm being casually generous with a colleague, one licence quietly
running two offices — visible rather than invisible. That is the realistic
case, and this covers it.

WHAT LEAVES THE MACHINE. A hash, plus the hostname and OS version. Not the raw
MachineGuid, not the disk serial. The hash is stable enough to recognise a
machine and useless for anything else — it cannot be reversed into hardware
identifiers, and it is meaningless outside this product.

ONLY THE HOST MACHINE HAS ONE. Colleagues reach the app over the LAN through a
browser; their PCs never run this code, never hold a licence key and never
fetch a kit. One firm is one host is one fingerprint.
"""
from __future__ import annotations

import hashlib
import logging
import platform
import socket
import subprocess
import sys
from typing import Optional

log = logging.getLogger("paraplanner.fingerprint")

_cached: Optional[str] = None


def _windows_machine_guid() -> str:
    """The Windows installation's own id. Survives reboots and app reinstalls.

    Changes when Windows is reinstalled, which is correct: that is a different
    machine as far as a licence is concerned, and it should come back for
    approval.
    """
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            return str(winreg.QueryValueEx(k, "MachineGuid")[0])
    except Exception:                               # noqa: BLE001
        return ""


def _volume_serial() -> str:
    """The system drive's serial. Different disk, different machine."""
    try:
        out = subprocess.run(
            ["cmd", "/c", "vol", "C:"], capture_output=True, text=True, errors="replace",
            timeout=10, creationflags=0x08000000)   # CREATE_NO_WINDOW
        for line in (out.stdout or "").splitlines():
            if "-" in line and any(c.isdigit() for c in line):
                return line.strip().split()[-1]
    except Exception:                               # noqa: BLE001
        pass
    return ""


def _fallback() -> str:
    """Non-Windows, or a machine that gave us nothing.

    Deliberately weak and deliberately used: a fingerprint that raises would
    stop the app starting, and a licensing check must never be the reason a
    firm cannot open their own case files. A weak fingerprint still groups
    repeat visits from the same machine.
    """
    try:
        import uuid
        return f"{uuid.getnode():x}"                # MAC address as an integer
    except Exception:                               # noqa: BLE001
        return "unknown"


def fingerprint() -> str:
    """A stable, opaque id for this machine. Never raises."""
    global _cached
    if _cached:
        return _cached
    parts = []
    try:
        if platform.system() == "Windows":
            parts = [_windows_machine_guid(), _volume_serial()]
        parts = [p for p in parts if p]
        if not parts:
            parts = [_fallback()]
        parts.append(platform.node() or "")
        seed = "|".join(parts) + "|paraiq-machine-v1"
        _cached = "mac_" + hashlib.sha256(seed.encode()).hexdigest()[:24]
    except Exception as exc:                        # noqa: BLE001
        log.warning("fingerprint failed, using fallback: %s", exc)
        _cached = "mac_unknown"
    return _cached


def machine_facts() -> dict:
    """What the control plane is told about this machine.

    The hostname is here because an id alone is unusable in an admin screen:
    "mac_9f3a…" tells you nothing, "RECEPTION-PC" tells you which desk to walk
    to. It is the firm's own machine name, not a person's name.
    """
    try:
        host = socket.gethostname()
    except Exception:                               # noqa: BLE001
        host = ""
    # THE VERSION BELONGS IN HERE, NOT AT THE CALL SITE. It used to be added by
    # hand by whichever caller remembered, which meant anything that registered
    # a machine without remembering — the kit client, the heartbeat — wrote a
    # blank app_version over a good one. A machine's row would show a version
    # or not depending on which code path last touched it.
    from app.version import APP_VERSION

    return {
        "fingerprint": fingerprint(),
        "hostname": host,
        "os": _os_name(),
        "app_version": APP_VERSION,
    }


def _os_name() -> str:
    """The operating system, named the way its owner would name it.

    WINDOWS 11 REPORTS ITSELF AS 10. Microsoft never bumped the major version:
    Windows 11 is still 10.0, and only the build number separates them — 22000
    and above is 11. platform.release() reads the major version alone, so every
    Windows 11 machine ever licensed appeared in the control panel as "Windows
    10". Harmless until somebody is diagnosing a fault over the phone and the
    panel disagrees with what the person is looking at, at which point it costs
    the one thing a support call cannot spare: trust in the readout.
    """
    system = platform.system()
    if system != "Windows":
        return f"{system} {platform.release()}".strip()

    release = platform.release()
    try:
        build = sys.getwindowsversion().build       # type: ignore[attr-defined]
        if release == "10" and build >= 22000:
            release = "11"
    except Exception:                               # noqa: BLE001
        pass
    return f"Windows {release}"
