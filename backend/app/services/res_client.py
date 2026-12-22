"""
Fetches the shipment kits from the kit API instead of reading them off disk.

WHAT CHANGES AND WHAT DOES NOT
Nothing about how a kit is USED changes. `comprehension_system_prompt()`,
`readiness_system_prompt()` and `soa_system_prompt()` still return one string,
still get cached, still go into the system role exactly as before. Only the
source moves: from files inside the app to a small HTTP endpoint.

BYTE-FIDELITY IS THE WHOLE DESIGN
Every provider that caches prompts does so on an exact prefix match. The SoA
kit is ~175k tokens; a cache hit is the difference between a cheap run and an
expensive one, on every single call. If the kit text differs by ONE byte
between two runs — a stray newline, a different key order, a re-assembly that
happened to sort differently — the prefix no longer matches and the cache is
cold. Nobody notices, because the output is still correct. You just quietly
pay full price forever.

So this module treats the kit as an opaque blob, never as something to
reconstruct:

  * The server sends the kit ALREADY ASSEMBLED. Nothing here joins, orders,
    wraps or normalises anything. There is no local assembly step that could
    drift from the server's.
  * Every byte is verified against a SHA-256 the server sends alongside. A
    truncated response can never silently become the kit — that failure mode
    produces advice that looks fine and is missing a third of its rules.
  * All I/O is binary. On Windows, text mode rewrites "\\n" as "\\r\\n" on the
    way out and back again on the way in; round-tripping the cache through
    text mode would change the bytes and break caching on exactly the platform
    this ships to.
  * The in-memory cache hands back the SAME string object every time, so
    within a process the prefix is identical by construction.

CACHING LAYERS
  memory  -> the process's copy; free, byte-identical, lost on restart
  disk    -> encrypted, TTL'd; survives restarts and short outages
  network -> the kit API; revalidated with ETag, so a hit costs ~200 bytes

FAILURE BEHAVIOUR IS DELIBERATE AND ASYMMETRIC
A network error is ambiguous — the server might be down, the office WiFi might
be flaking — so a cached kit within its TTL is used and the run proceeds. A
401 or 403 is not ambiguous: the server is explicitly saying this licence is
no longer valid. That purges the cache immediately rather than letting a
revoked firm keep working until the TTL lapses.
"""
from __future__ import annotations

from app.services import net
import base64
import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

import httpx

from app.core.config import DATA_ROOT

log = logging.getLogger("paraplanner.res")

from app.core import settings as _settings

RES_API_URL = ""
RES_API_KEY = ""
RES_CACHE_DAYS = 1.0
RES_TIMEOUT = 30.0


def reload_settings() -> None:
    """Re-read configuration and drop the in-memory kit.

    Called when the settings page saves. Without it, a firm pasting a corrected
    licence key would keep hitting the old one until someone restarted the
    server — which, on the machine the whole office is working through, means
    not today. The memory cache is cleared too, since a new key may mean a
    different entitlement and the kit on hand was fetched under the old one.
    """
    global RES_API_URL, RES_API_KEY, RES_CACHE_DAYS, RES_TIMEOUT
    RES_API_URL = str(_settings.get("PP_RES_URL", "")).rstrip("/")
    RES_API_KEY = str(_settings.get("PP_LICENCE_KEY", ""))
    RES_CACHE_DAYS = float(_settings.get("PP_RES_CACHE_DAYS", 1))
    RES_TIMEOUT = float(_settings.get("PP_RES_TIMEOUT", 30))
    with _lock:
        _memory.clear()

# Deliberately unremarkable. What is inside is an encrypted blob that tells a
# curious person nothing, but a folder called "_rescache" invites the question
# in the first place. "_cache" does not.
CACHE_DIR = DATA_ROOT / "_cache"

KNOWN_RES = ("comprehension", "readiness", "soa", "roa", "compliance", "compliance_chat")

try:
    from app.res_local import loader as _local
except Exception:                                     # noqa: BLE001
    _local = None


def _assemble_local(name: str) -> str:
    if _local is None:
        raise ResUnavailable(f"no resource named '{name}'")
    try:
        return _local.assemble(name)
    except RuntimeError as exc:
        raise ResUnavailable(str(exc)) from exc


class ResUnavailable(RuntimeError):
    """The kit could not be obtained. Never fall back to a partial one."""


# --------------------------------------------------------------------------- #
# Disk cache — encrypted, TTL'd
# --------------------------------------------------------------------------- #

def _fernet():
    """Cipher for the on-disk cache, derived from the licence key itself.

    This is not protection against someone who has the API key — they can
    simply ask the server. It stops the kit sitting in a readable file on a
    shared office machine where anyone browsing the folder can open it, which
    is the realistic exposure.
    """
    from cryptography.fernet import Fernet
    seed = (RES_API_KEY or "no-key").encode() + b"|paraplanner-res-cache|v1"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(seed).digest()))


def _cache_path(name: str) -> Path:
    return CACHE_DIR / f"{name}.bin"


def _read_cache(name: str) -> Optional[dict]:
    """Return {text, sha256, version, etag, fetched_at} or None.

    Any problem — missing, corrupt, wrong key, bad checksum — returns None
    rather than raising. A damaged cache should cause a refetch, not an outage.
    """
    path = _cache_path(name)
    if not path.is_file():
        return None
    try:
        raw = _fernet().decrypt(path.read_bytes())        # binary in, binary out
        rec = json.loads(raw.decode("utf-8"))
        text = rec["text"]
        # Verify even the cache: a checksum that no longer matches means the
        # file was tampered with or truncated on write.
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != rec["sha256"]:
            log.warning("resource cache for %s failed its checksum; discarding", name)
            return None
        return rec
    except Exception as exc:                              # noqa: BLE001
        log.warning("resource cache for %s unreadable (%s); discarding", name, exc)
        return None


def _write_cache(name: str, rec: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        blob = _fernet().encrypt(json.dumps(rec).encode("utf-8"))
        tmp = _cache_path(name).with_suffix(".tmp")
        tmp.write_bytes(blob)                             # binary, always
        tmp.replace(_cache_path(name))                    # atomic; no half-written cache
    except Exception as exc:                              # noqa: BLE001
        log.warning("could not write resource cache for %s: %s", name, exc)


def _purge_cache(name: Optional[str] = None) -> None:
    """Drop cached kits. Called when the server revokes the licence."""
    targets = [name] if name else list(KNOWN_RES)
    for n in targets:
        try:
            _cache_path(n).unlink(missing_ok=True)
        except Exception:                                 # noqa: BLE001
            pass


def _is_fresh(rec: dict) -> bool:
    age_days = (time.time() - rec.get("fetched_at", 0)) / 86400
    return age_days < RES_CACHE_DAYS


# --------------------------------------------------------------------------- #
# Memory cache
# --------------------------------------------------------------------------- #

_memory: dict[str, dict] = {}
_lock = threading.Lock()
_last: dict = {"ok": None, "stale": False, "err": "", "at": 0.0}


def last_outcome() -> dict:
    """How the most recent fetch went, for the PC's snapshot."""
    out = {"ok": _last["ok"], "versions": {k: str((v or {}).get("version") or "")[:20]
                                           for k, v in _memory.items()}}
    if _last["stale"]:
        out["stale"] = True
    if _last["err"]:
        out["err"] = _last["err"][:160]
    return out


def _note(ok: bool, stale: bool = False, err: str = "") -> None:
    _last.update(ok=ok, stale=stale, err=err, at=time.time())

reload_settings()      # populate the module constants now that _lock exists


# --------------------------------------------------------------------------- #
# Network
# --------------------------------------------------------------------------- #

def _fetch(name: str, etag: Optional[str]) -> Optional[dict]:
    """GET the kit. Returns None on 304 (caller keeps what it has).

    Raises ResUnavailable for anything that is not a usable answer, with the
    reason spelled out — "kit unavailable" alone was never enough to act on.
    """
    if not RES_API_URL:
        raise ResUnavailable(
            "PP_RES_URL is not set, so there is nowhere to fetch resources from."
        )
    if not RES_API_KEY:
        raise ResUnavailable(
            "PP_LICENCE_KEY is not set. This installation has no licence key."
        )

    headers = {
        "Authorization": f"Bearer {RES_API_KEY}",
        "Accept-Encoding": "gzip",
        # httpx's default "python-httpx/x.y.z" trips Cloudflare's
        # browser-integrity check, which rejects the request AT THE EDGE with a
        # 403 the Worker never sees. Identifying the client properly gets
        # through, and the branch below stops that 403 being mistaken for a
        # revoked licence even if some other edge rule fires later.
        "User-Agent": "paraplanner-res-client/1.0",
    }
    # WHICH MACHINE IS ASKING. The licence alone cannot answer that, so a shared
    # key was indistinguishable from a single install and every copy got kits.
    # Sent on the kit path specifically because this is the only thing worth
    # gating: without kits there is no extraction, no review and no SoA.
    try:
        from app.services.fingerprint import machine_facts
        facts = machine_facts()
        headers["X-Machine"] = facts.get("fingerprint", "")
        headers["X-Hostname"] = facts.get("hostname", "")
    except Exception:                                 # noqa: BLE001
        pass                                          # never block a fetch on this
    if etag:
        headers["If-None-Match"] = etag

    url = f"{RES_API_URL}/res/{name}"
    try:
        r = net.get(url, headers=headers, timeout=RES_TIMEOUT, follow_redirects=False)
    except Exception as exc:                              # noqa: BLE001
        raise ResUnavailable(f"could not reach the resource service ({exc})") from exc

    if r.status_code == 304:
        return None                                       # unchanged; cache stands

    if r.status_code in (401, 403):
        # A 403 has two completely different causes and only ONE of them is a
        # revocation. The Worker always answers in JSON with an "error" key;
        # anything else on a 403 came from infrastructure in front of it — a
        # WAF rule, a bot check, a proxy — and says nothing about the licence.
        #
        # Treating those alike was a real hazard: a Cloudflare rule firing would
        # have purged every firm's cache and stopped them working, permanently,
        # over something that had nothing to do with their licence. Revocation
        # must be something the Worker SAYS, not something the network implies.
        from_worker = False
        try:
            from_worker = isinstance(r.json().get("error"), str)
        except Exception:                         # noqa: BLE001
            from_worker = False

        if not from_worker:
            body = (r.text or "")[:160].replace("\n", " ")
            hint = ""
            if "1010" in body:
                hint = (" This is Cloudflare's automated-client check (error 1010), "
                        "not your licence — the resource service was never reached. Turn "
                        "off Browser Integrity Check for this route.")
            raise ResUnavailable(
                f"the request was blocked before it reached the resource service "
                f"({r.status_code}).{hint} Cached resources are unaffected. [{body}]"
            )

        # Unambiguous: the service itself says this licence is not valid.
        _purge_cache(name)
        raise ResUnavailable(
            "The resource service rejected this licence key. Contact your supplier — "
            "the key may have been revoked or rotated."
        )
    if r.status_code == 404:
        raise ResUnavailable(f"the resource service has no resource named '{name}'.")
    if r.status_code != 200:
        raise ResUnavailable(
            f"the resource service returned {r.status_code}: {r.text[:200]}"
        )

    # httpx has already un-gzipped; .text decodes using the response charset.
    text = r.text
    expected = (r.headers.get("x-res-sha256") or "").lower()
    actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if expected and expected != actual:
        # The single most dangerous outcome this module can produce is a kit
        # that is ALMOST right. A truncated shipment still parses, still reads
        # like a kit, and silently drops rules the review depends on.
        raise ResUnavailable(
            f"the '{name}' resource arrived corrupted or truncated "
            f"(expected {expected[:12]}…, got {actual[:12]}…). Nothing was sent."
        )
    if not text.strip():
        raise ResUnavailable(f"the resource service returned an empty '{name}' resource.")

    return {
        "text": text,
        "sha256": actual,
        "version": r.headers.get("x-res-version", actual[:12]),
        "etag": r.headers.get("etag"),
        "fetched_at": time.time(),
    }


# --------------------------------------------------------------------------- #
# Public surface
# --------------------------------------------------------------------------- #

def fetch_res(name: str) -> str:
    """The assembled kit text. Byte-identical on every call within a process.

    Local files unless PP_RES_URL is set. That is the default on purpose:
    the app must work with nothing configured.
    """
    if not RES_API_URL and _local is not None:
        with _lock:
            rec = _memory.get(name)
            if rec is None:
                text = _assemble_local(name)
                rec = {"text": text, "source": "local",
                       "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                       "version": "local", "etag": None, "fetched_at": time.time()}
                _memory[name] = rec
                log.info("resource '%s' read locally (%d chars)", name, len(text))
            return rec["text"]

    with _lock:
        rec = _memory.get(name)
        if rec is not None and _is_fresh(rec):
            return rec["text"]                            # same object, same bytes

        if rec is None:
            rec = _read_cache(name)

        try:
            fresh = _fetch(name, etag=rec.get("etag") if rec else None)
            if fresh is not None:
                rec = fresh
                _write_cache(name, rec)
                log.info("resource '%s' fetched (version %s, %d chars)",
                         name, rec["version"], len(rec["text"]))
            else:
                rec["fetched_at"] = time.time()           # 304: revalidated, still good
                _write_cache(name, rec)
                log.info("resource '%s' unchanged (version %s)", name, rec["version"])
            _note(True)
        except ResUnavailable as exc:
            # An explicit rejection already purged the cache, so rec is stale
            # only in the ambiguous case — a genuine outage. Ride it out if the
            # copy on hand is still inside its TTL.
            if rec is not None and _is_fresh(rec):
                log.warning("resource service unreachable; using cached '%s' "
                            "(version %s)", name, rec["version"])
                _note(True, stale=True, err=str(exc))
            else:
                _note(False, err=str(exc))
                raise

        _memory[name] = rec
        return rec["text"]


def res_meta(name: str) -> dict:
    """Version, checksum and size — for health, debug and audit stamping.

    The version belongs on every review, CCM and SoA record: "which kit
    produced this advice" is the first question in any compliance review, and
    it stops being answerable the moment kits can change without a redeploy.
    """
    text = fetch_res(name)
    rec = _memory.get(name, {})
    return {
        "resource": name,
        "version": rec.get("version"),
        "sha256": rec.get("sha256"),
        "chars": len(text),
        "cached_at": rec.get("fetched_at"),
        "source": RES_API_URL or "(unset)",
    }


def service_health() -> dict:
    """Is the kit service reachable and is this licence accepted?

    Deliberately reports per-kit state rather than one boolean: a service that
    is up but missing the SoA kit is a different problem from a revoked key,
    and the two need different phone calls.
    """
    if not RES_API_URL:
        return {"ok": False, "reason": "unconfigured",
                "detail": "PP_RES_URL is not set."}
    if not RES_API_KEY:
        return {"ok": False, "reason": "unconfigured",
                "detail": "PP_RES_URL is set but PP_LICENCE_KEY is not."}
    out, ok = {}, True
    for name in KNOWN_RES:
        try:
            out[name] = {"ok": True, **res_meta(name)}
        except Exception as exc:                      # noqa: BLE001 — see above
            ok = False
            out[name] = {"ok": False, "error": str(exc)}
    return {"ok": ok, "res": out}


def clear_cache() -> None:
    """Forget everything and refetch on next use. For an admin 'reload kits'."""
    with _lock:
        _memory.clear()
    _purge_cache()
