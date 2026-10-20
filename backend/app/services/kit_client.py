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

log = logging.getLogger("paraplanner.kits")

from app.core import settings as _settings

KIT_API_URL = ""
KIT_API_KEY = ""
KIT_CACHE_TTL_DAYS = 7.0
KIT_TIMEOUT = 30.0


def reload_settings() -> None:
    """Re-read configuration and drop the in-memory kit.

    Called when the settings page saves. Without it, a firm pasting a corrected
    licence key would keep hitting the old one until someone restarted the
    server — which, on the machine the whole office is working through, means
    not today. The memory cache is cleared too, since a new key may mean a
    different entitlement and the kit on hand was fetched under the old one.
    """
    global KIT_API_URL, KIT_API_KEY, KIT_CACHE_TTL_DAYS, KIT_TIMEOUT
    KIT_API_URL = str(_settings.get("PP_KIT_API_URL", "")).rstrip("/")
    KIT_API_KEY = str(_settings.get("PP_KIT_API_KEY", ""))
    KIT_CACHE_TTL_DAYS = float(_settings.get("PP_KIT_CACHE_TTL_DAYS", 7))
    KIT_TIMEOUT = float(_settings.get("PP_KIT_TIMEOUT", 30))
    with _lock:
        _memory.clear()

# Deliberately unremarkable. What is inside is an encrypted blob that tells a
# curious person nothing, but a folder called "_kitcache" invites the question
# in the first place. "_cache" does not.
CACHE_DIR = DATA_ROOT / "_cache"

KNOWN_KITS = ("comprehension", "readiness", "soa")

# ---------------------------------------------------------------------------
# LOCAL FILES ARE THE DEFAULT. The kit API is opt-in.
#
# With PP_KIT_API_URL unset, kits are assembled from app/kits/ exactly as they
# were before this module existed — same files, same order, same bytes. Set
# PP_KIT_API_URL and it fetches instead.
#
# The working path should never have been removed. Replacing it outright meant
# a problem anywhere in the new chain — network, licence, Cloudflare, provider —
# looked like a broken app, with no way to tell which. One env var now
# separates "is my app working" from "is my kit service working", and either
# question can be answered without touching the other.
# ---------------------------------------------------------------------------
KITS_DIR = Path(__file__).resolve().parents[1] / "kits"

_LOCAL_SPEC = {
    "comprehension": ["1_identity_and_craft.md", "2_guards.md", "3_output_spec.md"],
    "readiness": ["1_identity_and_craft.md", "2_guards.md",
                  "requirement_index.json", "3_output_spec.md"],
    "soa": None,        # the six layer files, in layer order
}

_INDEX_BANNER = (
    "========================================================================\n"
    "REQUIREMENT INDEX — generated from the writer kit; the ONLY source of\n"
    "requirements (guard RG-5). JSON follows.\n"
    "========================================================================\n"
)


def _local_files(name: str) -> list[str]:
    listed = _LOCAL_SPEC[name]
    if listed is not None:
        return listed
    soa_dir = KITS_DIR / "soa"
    # A MISSING FOLDER IS THIS MODULE'S ERROR, not pathlib's. iterdir() raises
    # FileNotFoundError, which is not a KitUnavailable — so every caller's
    # `except KitUnavailable` missed it and it surfaced as a 500 from
    # /health/kits with a stack trace and no explanation. The likeliest way to
    # meet it is an installer that shipped without the kits folder, which is
    # exactly when a readable message matters most.
    if not soa_dir.is_dir():
        raise KitUnavailable(
            f"the kit folder {soa_dir} does not exist. This installation has no "
            f"local kits — either restore app/kits/ or set PP_KIT_API_URL to "
            f"fetch them from the kit service."
        )
    # Sorted by the leading layer NUMBER, not by name, so layer10 would not
    # sort between layer1 and layer2 if the kit ever grows that far.
    found = sorted(
        (f for f in soa_dir.iterdir()
         if f.is_file() and f.name.startswith("layer")),
        key=lambda f: int("".join(c for c in f.name.split("_")[0] if c.isdigit()) or 0),
    )
    if not found:
        raise KitUnavailable(
            f"no layer files were found in {soa_dir}, so the soa kit cannot be "
            f"assembled."
        )
    return [f.name for f in found]


def _assemble_local(name: str) -> str:
    """Read the kit straight off disk, in order. No network, no licence.

    Files are read as BYTES and decoded explicitly: read_text() applies
    universal-newline translation, which rewrites CRLF to LF and would make the
    local text differ from the served text on Windows.
    """
    if name not in _LOCAL_SPEC:
        raise KitUnavailable(f"no kit named '{name}'")
    kit_dir = KITS_DIR / name
    parts = []
    for fname in _local_files(name):
        path = kit_dir / fname
        if not path.is_file():
            raise KitUnavailable(
                f"{path} is missing — refusing to send a partial '{name}' kit."
            )
        text = path.read_bytes().decode("utf-8")
        if fname.endswith(".json"):
            text = _INDEX_BANNER + text
        parts.append(text)
    return "\n\n".join(parts)


class KitUnavailable(RuntimeError):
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
    seed = (KIT_API_KEY or "no-key").encode() + b"|paraplanner-kit-cache|v1"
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
            log.warning("kit cache for %s failed its checksum; discarding", name)
            return None
        return rec
    except Exception as exc:                              # noqa: BLE001
        log.warning("kit cache for %s unreadable (%s); discarding", name, exc)
        return None


def _write_cache(name: str, rec: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        blob = _fernet().encrypt(json.dumps(rec).encode("utf-8"))
        tmp = _cache_path(name).with_suffix(".tmp")
        tmp.write_bytes(blob)                             # binary, always
        tmp.replace(_cache_path(name))                    # atomic; no half-written cache
    except Exception as exc:                              # noqa: BLE001
        log.warning("could not write kit cache for %s: %s", name, exc)


def _purge_cache(name: Optional[str] = None) -> None:
    """Drop cached kits. Called when the server revokes the licence."""
    targets = [name] if name else list(KNOWN_KITS)
    for n in targets:
        try:
            _cache_path(n).unlink(missing_ok=True)
        except Exception:                                 # noqa: BLE001
            pass


def _is_fresh(rec: dict) -> bool:
    age_days = (time.time() - rec.get("fetched_at", 0)) / 86400
    return age_days < KIT_CACHE_TTL_DAYS


# --------------------------------------------------------------------------- #
# Memory cache
# --------------------------------------------------------------------------- #

_memory: dict[str, dict] = {}
_lock = threading.Lock()

reload_settings()      # populate the module constants now that _lock exists


# --------------------------------------------------------------------------- #
# Network
# --------------------------------------------------------------------------- #

def _fetch(name: str, etag: Optional[str]) -> Optional[dict]:
    """GET the kit. Returns None on 304 (caller keeps what it has).

    Raises KitUnavailable for anything that is not a usable answer, with the
    reason spelled out — "kit unavailable" alone was never enough to act on.
    """
    if not KIT_API_URL:
        raise KitUnavailable(
            "PP_KIT_API_URL is not set, so there is nowhere to fetch kits from."
        )
    if not KIT_API_KEY:
        raise KitUnavailable(
            "PP_KIT_API_KEY is not set. This installation has no licence key."
        )

    headers = {
        "Authorization": f"Bearer {KIT_API_KEY}",
        "Accept-Encoding": "gzip",
        # httpx's default "python-httpx/x.y.z" trips Cloudflare's
        # browser-integrity check, which rejects the request AT THE EDGE with a
        # 403 the Worker never sees. Identifying the client properly gets
        # through, and the branch below stops that 403 being mistaken for a
        # revoked licence even if some other edge rule fires later.
        "User-Agent": "paraplanner-kit-client/1.0",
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

    url = f"{KIT_API_URL}/kits/{name}"
    try:
        r = httpx.get(url, headers=headers, timeout=KIT_TIMEOUT, follow_redirects=False)
    except Exception as exc:                              # noqa: BLE001
        raise KitUnavailable(f"could not reach the kit service ({exc})") from exc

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
                        "not your licence — the kit service was never reached. Turn "
                        "off Browser Integrity Check for this route.")
            raise KitUnavailable(
                f"the request was blocked before it reached the kit service "
                f"({r.status_code}).{hint} Cached kits are unaffected. [{body}]"
            )

        # Unambiguous: the service itself says this licence is not valid.
        _purge_cache(name)
        raise KitUnavailable(
            "The kit service rejected this licence key. Contact your supplier — "
            "the key may have been revoked or rotated."
        )
    if r.status_code == 404:
        raise KitUnavailable(f"the kit service has no kit named '{name}'.")
    if r.status_code != 200:
        raise KitUnavailable(
            f"the kit service returned {r.status_code}: {r.text[:200]}"
        )

    # httpx has already un-gzipped; .text decodes using the response charset.
    text = r.text
    expected = (r.headers.get("x-kit-sha256") or "").lower()
    actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if expected and expected != actual:
        # The single most dangerous outcome this module can produce is a kit
        # that is ALMOST right. A truncated shipment still parses, still reads
        # like a kit, and silently drops rules the review depends on.
        raise KitUnavailable(
            f"the '{name}' kit arrived corrupted or truncated "
            f"(expected {expected[:12]}…, got {actual[:12]}…). Nothing was sent."
        )
    if not text.strip():
        raise KitUnavailable(f"the kit service returned an empty '{name}' kit.")

    return {
        "text": text,
        "sha256": actual,
        "version": r.headers.get("x-kit-version", actual[:12]),
        "etag": r.headers.get("etag"),
        "fetched_at": time.time(),
    }


# --------------------------------------------------------------------------- #
# Public surface
# --------------------------------------------------------------------------- #

def fetch_kit(name: str) -> str:
    """The assembled kit text. Byte-identical on every call within a process.

    Local files unless PP_KIT_API_URL is set. That is the default on purpose:
    the app must work with nothing configured.
    """
    if not KIT_API_URL:
        with _lock:
            rec = _memory.get(name)
            if rec is None:
                text = _assemble_local(name)
                rec = {"text": text, "source": "local",
                       "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                       "version": "local", "etag": None, "fetched_at": time.time()}
                _memory[name] = rec
                log.info("kit '%s' read from %s (%d chars)",
                         name, KITS_DIR / name, len(text))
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
                log.info("kit '%s' fetched (version %s, %d chars)",
                         name, rec["version"], len(rec["text"]))
            else:
                rec["fetched_at"] = time.time()           # 304: revalidated, still good
                _write_cache(name, rec)
                log.info("kit '%s' unchanged (version %s)", name, rec["version"])
        except KitUnavailable:
            # An explicit rejection already purged the cache, so rec is stale
            # only in the ambiguous case — a genuine outage. Ride it out if the
            # copy on hand is still inside its TTL.
            if rec is not None and _is_fresh(rec):
                log.warning("kit service unreachable; using cached '%s' "
                            "(version %s)", name, rec["version"])
            else:
                raise

        _memory[name] = rec
        return rec["text"]


def kit_meta(name: str) -> dict:
    """Version, checksum and size — for health, debug and audit stamping.

    The version belongs on every review, CCM and SoA record: "which kit
    produced this advice" is the first question in any compliance review, and
    it stops being answerable the moment kits can change without a redeploy.
    """
    text = fetch_kit(name)
    rec = _memory.get(name, {})
    return {
        "kit": name,
        "version": rec.get("version"),
        "sha256": rec.get("sha256"),
        "chars": len(text),
        "cached_at": rec.get("fetched_at"),
        "source": KIT_API_URL or "(unset)",
    }


def service_health() -> dict:
    """Is the kit service reachable and is this licence accepted?

    Deliberately reports per-kit state rather than one boolean: a service that
    is up but missing the SoA kit is a different problem from a revoked key,
    and the two need different phone calls.
    """
    if not KIT_API_URL:
        out = {}
        ok = True
        for name in KNOWN_KITS:
            try:
                out[name] = {"ok": True, "source": "local",
                             "chars": len(fetch_kit(name))}
            # Exception, not just KitUnavailable. A HEALTH endpoint that raises
            # is the one endpoint that must not: whoever calls it is already
            # trying to find out what is wrong, and a 500 tells them less than
            # any message could. Reporting the fault is its whole job.
            except Exception as exc:                  # noqa: BLE001
                ok = False
                out[name] = {"ok": False, "error": str(exc)}
        return {"ok": ok, "source": "local files", "kits": out,
                "detail": "PP_KIT_API_URL is not set, so kits are read from "
                          "app/kits/. Set it to use the kit service instead."}
    if not KIT_API_KEY:
        return {"ok": False, "reason": "unconfigured",
                "detail": "PP_KIT_API_URL is set but PP_KIT_API_KEY is not."}
    out, ok = {}, True
    for name in KNOWN_KITS:
        try:
            out[name] = {"ok": True, **kit_meta(name)}
        except Exception as exc:                      # noqa: BLE001 — see above
            ok = False
            out[name] = {"ok": False, "error": str(exc)}
    return {"ok": ok, "kits": out}


def verify_against_local() -> dict:
    """Compare what the API delivers against the files in app/kits/.

    The one question worth answering directly: is the kit the model receives
    the same kit it received when these were read off disk? Everything else is
    inference. This reads both, hashes both, and says.

    Both sides are compared as BYTES. A difference of one newline is a
    difference, and it would be invisible in any character count.
    """
    out, all_match = {}, True
    for name in KNOWN_KITS:
        row: dict = {}
        try:
            local = _assemble_local(name)
            row["local_chars"] = len(local)
            row["local_sha256"] = hashlib.sha256(local.encode("utf-8")).hexdigest()
        except Exception as exc:                  # noqa: BLE001
            row["local_error"] = str(exc)
            local = None

        if not KIT_API_URL:
            row["served"] = "not configured — PP_KIT_API_URL is unset"
            out[name] = row
            continue

        try:
            # Bypass every cache: the point is what the SERVICE holds right
            # now, not what this process happens to be holding.
            fresh = _fetch(name, etag=None)
            served = fresh["text"]
            row["served_chars"] = len(served)
            row["served_sha256"] = fresh["sha256"]
            row["served_version"] = fresh["version"]
        except Exception as exc:                  # noqa: BLE001
            row["served_error"] = str(exc)
            served = None

        if local is not None and served is not None:
            same = local == served
            row["identical"] = same
            all_match = all_match and same
            if not same:
                row["first_difference_at"] = next(
                    (i for i, (a, b) in enumerate(zip(local, served)) if a != b),
                    min(len(local), len(served)),
                )
        else:
            all_match = False
        out[name] = row
    return {"identical": all_match, "kits": out}


def clear_cache() -> None:
    """Forget everything and refetch on next use. For an admin 'reload kits'."""
    with _lock:
        _memory.clear()
    _purge_cache()
