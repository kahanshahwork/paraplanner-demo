"""
What a signed release and a signed order look like, and how to check them.

STANDARD LIBRARY ONLY. Used by three programs that must agree to the byte:
  * installer/build.py             makes a release and signs it
  * the admin panel                signs orders (its own copy of this file and of
                                   ed25519.py sits beside it)
  * the updater on a client's PC   verifies both, and trusts nothing else

A RELEASE is a folder of three files:
    ParaIQ-release-<channel>-<version>.zip   the program files (never python\\)
    release.json                             what is in it, with SHA-256 of each file
    release.sig                               signature over release.json

AN ORDER is a small JSON document saying "this PC (or every PC of this channel):
update to / repair to / remove". It is signed too. The Worker only RELAYS orders.

DOMAIN SEPARATION. The signed bytes begin with a label, so a signature made for a
release can never be replayed as an order, or the other way round.

THE RULES A CLIENT ENFORCES (see updater_core.py)
  * the signature is checked against the public key built into the program;
  * a release that is OLDER than what is installed is refused (no downgrade
    attacks), unless a signed order says so explicitly;
  * an order for one PC is useless on another (install_id is inside the signature);
  * an order has an expiry; an old order cannot be replayed later;
  * REMOVE can never be addressed to "every PC".
"""
from __future__ import annotations

import base64
import json
import re
import time
from typing import Optional

try:                                   # beside this file when run on a client PC
    import ed25519 as _ed
except ImportError:                    # as a package when imported by the tests / build
    from . import ed25519 as _ed       # type: ignore

RELEASE_LABEL = b"paraiq-release-v1\n"
ORDER_LABEL = b"paraiq-order-v1\n"

ACTIONS = ("update", "repair", "remove")
ALL_PCS = "*"
MAX_ORDER_DAYS = 30

_VERSION = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
_NONCE = re.compile(r"^[0-9a-f]{16,64}$")
_INSTALL = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_CHANNEL = re.compile(r"^[a-z][a-z0-9-]{0,15}$")


def version_tuple(v: str) -> tuple:
    return tuple(int(x) for x in str(v).split("."))


# --------------------------------------------------------------------------- #
# Keys
# --------------------------------------------------------------------------- #

def hex_to_bytes(s: str, n: int) -> bytes:
    s = re.sub(r"\s+", "", str(s))
    b = bytes.fromhex(s)
    if len(b) != n:
        raise ValueError(f"expected {n} bytes")
    return b


def read_public(text: str) -> bytes:
    """The public key file: 64 hex characters, optionally with # comment lines."""
    lines = [l for l in str(text).splitlines() if l.strip() and not l.strip().startswith("#")]
    return hex_to_bytes("".join(lines), 32)


# --------------------------------------------------------------------------- #
# Releases
# --------------------------------------------------------------------------- #

def sign_release(seed: bytes, release_json: bytes) -> str:
    return _ed.sign(seed, RELEASE_LABEL + release_json).hex()


def verify_release(public: bytes, release_json: bytes, sig_hex: str) -> Optional[dict]:
    """The parsed release if (and only if) the signature is genuine and the
    document is well formed. None otherwise."""
    try:
        sig = bytes.fromhex(str(sig_hex).strip())
    except ValueError:
        return None
    if not _ed.verify(public, RELEASE_LABEL + release_json, sig):
        return None
    try:
        doc = json.loads(release_json.decode("utf-8"))
    except Exception:                                          # noqa: BLE001
        return None
    if not isinstance(doc, dict) or doc.get("format") != 1:
        return None
    if not _VERSION.match(str(doc.get("version", ""))):
        return None
    if not isinstance(doc.get("build_seq"), int) or not _CHANNEL.match(str(doc.get("channel", ""))):
        return None
    if not isinstance(doc.get("files"), dict) or not doc["files"]:
        return None
    if not re.fullmatch(r"[0-9a-f]{64}", str(doc.get("zip_sha256", ""))):
        return None
    return doc


# --------------------------------------------------------------------------- #
# Orders
# --------------------------------------------------------------------------- #

def make_order(seed: bytes, *, action: str, install_id: str, channel: str,
               version: str = "", days: float = 7, nonce: str = "",
               allow_downgrade: bool = False, not_before: int = 0,
               note: str = "", now: Optional[int] = None) -> dict:
    """Build and sign an order. Returns {"order_b64", "sig", "order"}."""
    import secrets
    now = int(time.time()) if now is None else int(now)
    if action not in ACTIONS:
        raise ValueError("action must be one of " + ", ".join(ACTIONS))
    if action == "remove" and install_id == ALL_PCS:
        raise ValueError("a removal order must name one PC; it can never be sent to all")
    if action in ("update", "repair") and not _VERSION.match(version):
        raise ValueError("an update or repair order needs a version like 0.7.15")
    if not (install_id == ALL_PCS or _INSTALL.match(install_id)):
        raise ValueError("install_id looks wrong")
    if not _CHANNEL.match(channel):
        raise ValueError("channel looks wrong")
    if not 0 < days <= MAX_ORDER_DAYS:
        raise ValueError(f"an order must last between 0 and {MAX_ORDER_DAYS} days")
    doc = {
        "v": 1, "action": action, "install_id": install_id, "channel": channel,
        "version": version, "issued_at": now, "expires_at": now + int(days * 86400),
        "not_before": int(not_before), "nonce": nonce or secrets.token_hex(12),
        "allow_downgrade": bool(allow_downgrade), "note": str(note)[:120],
    }
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sig = _ed.sign(seed, ORDER_LABEL + raw).hex()
    return {"order_b64": base64.b64encode(raw).decode("ascii"), "sig": sig, "order": doc}


class OrderRefused(Exception):
    """The order is not one this PC may act on. The message says why, in words
    suitable for the admin panel's log (never for a client's screen)."""


def check_order(public: bytes, order_b64: str, sig_hex: str, *, install_id: str,
                channel: str, now: Optional[int] = None) -> dict:
    """The order's document, or OrderRefused."""
    now = int(time.time()) if now is None else int(now)
    try:
        raw = base64.b64decode(str(order_b64), validate=True)
        sig = bytes.fromhex(str(sig_hex).strip())
    except Exception as exc:                                   # noqa: BLE001
        raise OrderRefused("not decodable") from exc
    if not _ed.verify(public, ORDER_LABEL + raw, sig):
        raise OrderRefused("signature does not match")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception as exc:                                   # noqa: BLE001
        raise OrderRefused("not JSON") from exc
    if not isinstance(doc, dict) or doc.get("v") != 1 or doc.get("action") not in ACTIONS:
        raise OrderRefused("unknown order")
    if not _NONCE.match(str(doc.get("nonce", ""))):
        raise OrderRefused("bad nonce")
    if doc.get("channel") != channel:
        raise OrderRefused("for another channel")
    target = doc.get("install_id")
    if doc["action"] == "remove" and target != install_id:
        raise OrderRefused("a removal is valid only for the PC it names")
    if target not in (install_id, ALL_PCS):
        raise OrderRefused("for another PC")
    if not isinstance(doc.get("expires_at"), int) or doc["expires_at"] < now:
        raise OrderRefused("expired")
    if doc["expires_at"] - int(doc.get("issued_at") or 0) > MAX_ORDER_DAYS * 86400 + 60:
        raise OrderRefused("lasts too long")
    if int(doc.get("issued_at") or 0) > now + 3600:
        raise OrderRefused("dated in the future")
    if doc["action"] in ("update", "repair") and not _VERSION.match(str(doc.get("version", ""))):
        raise OrderRefused("no version")
    return doc
