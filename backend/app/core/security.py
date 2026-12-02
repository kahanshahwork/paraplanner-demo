"""
The app's security rules that are not about one feature: who may connect, how
often, through which address, and what the browser is told to refuse.

ONE MODULE, SO THE RULES CAN BE READ IN ONE PLACE. Every rule here is cheap: a
dictionary lookup, a string comparison, a header added to a response. Nothing in
this file reads the disk or the network on a request, so none of it can make the
app slower. (The one network-ish call, this PC's full DNS name, is made once, on
a background thread, at start-up.)

WHAT IS HERE
  * Names and paths that may be used on disk (safe_segment, safe_filename).
  * Rate limits held in memory (RateLimiter, login_guard).
  * The request gate (SecurityMiddleware): a malformed path, an address this PC
    does not answer to (DNS rebinding), a state-changing request from another
    website (CSRF), and the protective headers on every response, including the
    Content-Security-Policy on the page itself.

Plain ASGI, like FleetMiddleware, so streamed replies (chat, extraction, review)
pass through untouched: headers are added to the first message of a response and
the body is never read or buffered.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import logging
import re
import socket
import threading
import time
from collections import deque
from pathlib import Path
from typing import Iterable, Optional

log = logging.getLogger("paraplanner.security")


# --------------------------------------------------------------------------- #
# Names that may become part of a path on disk
# --------------------------------------------------------------------------- #

class UnsafeName(ValueError):
    """An id or file name that would leave the folder it is meant to name."""


# Characters no id the app makes ever contains, and that change what a path means:
# separators, a drive or alternate-data-stream colon, and control characters.
# 0.7.22 (round 4): also the characters Windows will not allow in a file name at all
# (" < > | ? *). On Linux those are legal, so a route given one looked for a file,
# found nothing and answered 404; on Windows the same name makes the file call
# itself fail (WinError 123), and a delete answered 500. The rule lives HERE, once,
# so every route that turns an id into a path inherits it and the id is refused
# before it can reach the disk, on either system.
_BAD_SEGMENT = re.compile(r'[/\\:"<>|?*\x00-\x1f\x7f]')


def safe_segment(value, what: str = "id") -> str:
    """`value` unchanged if it is safe as ONE folder or file name, else UnsafeName.

    Deliberately permissive: every id the app has ever made (cli_..., case_...,
    team_..., chat ids, run ids, the firm folder) passes untouched, including any
    older or hand-made one with spaces or capitals. What is refused is exactly
    what changes the meaning of a path: "", ".", "..", a separator, a colon, a
    control character, or something absurdly long.
    """
    s = "" if value is None else str(value)
    if (not s or s in (".", "..") or len(s) > 200 or _BAD_SEGMENT.search(s)
            or s != s.strip()
            # Windows drops a trailing dot, so "cli_1." would silently name "cli_1".
            or s.endswith(".")
            # CON, NUL, COM1 ... are devices on Windows whatever the extension
            # ("nul.zip" is still NUL), so they can never be a folder or file id.
            or s.partition(".")[0].strip().lower() in _WIN_RESERVED):
        raise UnsafeName(f"not a valid {what}")
    return s


_WIN_RESERVED = {"con", "prn", "aux", "nul",
                 *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_BAD_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')


def safe_filename(name, fallback: str = "file") -> str:
    """A file name that is safe to create on Windows, from whatever a browser sent.

    An ordinary name ("Fact find 2024.pdf") comes back exactly as it was. Only
    the dangerous parts change: any folder part is dropped (both / and \\), the
    characters Windows refuses or treats specially become "_", trailing dots and
    spaces go (Windows strips them silently, which makes two names one), a
    reserved device name (CON, NUL, COM1 ...) gets a leading "_", and a name too
    long for the folder is shortened with its extension kept.
    """
    s = str(name or "")
    s = s.replace("\\", "/").rsplit("/", 1)[-1]
    s = _BAD_FILENAME_CHARS.sub("_", s).strip().rstrip(". ")
    if not s or s in (".", ".."):
        s = fallback
    stem, dot, ext = s.partition(".")
    if stem.lower() in _WIN_RESERVED:
        s = "_" + s
    if len(s) > 255:                      # the most one NTFS name may hold
        p = Path(s)
        suffix = p.suffix[:20]
        s = p.stem[: 255 - len(suffix)] + suffix
    return s


# Files a case never needs and that should never be planted on the host through an
# upload. Only programs and scripts: every document, image, mail, sheet and archive
# type is still accepted exactly as before.
BLOCKED_UPLOAD_EXTENSIONS = {
    ".exe", ".dll", ".com", ".scr", ".pif", ".cpl", ".msi", ".msp", ".msc",
    ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".hta", ".lnk", ".reg", ".jar", ".appx", ".msix", ".sys", ".drv", ".ocx",
}

# Big enough that no real client file is ever refused (a scanned pack of several
# hundred pages is tens of megabytes); small enough that one request cannot fill
# the disk.
MAX_UPLOAD_BYTES = 500 * 1024 * 1024

# HOW BIG A WHOLE REQUEST MAY BE, checked before the app reads it.
#
# Every field already has its own limit, but a field limit is checked AFTER the
# body has been read into memory -- so a request of hundreds of megabytes was read
# in full before being refused. These stop it at the door, by the declared size
# when there is one and by counting as it arrives when there is not.
#
#   anything that is not a file upload   25 MB  -- the largest real one, a saved
#                                                  client picture, is a few MB
#   a file upload, signed in              2 GB  -- a batch of files; each file is
#                                                  still capped at 500 MB
#   a file upload, NOT signed in         64 KB  -- no route takes files without a
#                                                  sign-in, and the server would
#                                                  otherwise write the upload to
#                                                  disk before saying "sign in"
MAX_BODY_BYTES = 25 * 1024 * 1024
MAX_UPLOAD_REQUEST_BYTES = 2 * 1024 ** 3
MAX_ANON_UPLOAD_BYTES = 64 * 1024


# --------------------------------------------------------------------------- #
# Rate limits, in memory
# --------------------------------------------------------------------------- #

class RateLimiter:
    """At most `limit` hits per `window` seconds for each key. Thread-safe.

    In memory on purpose: it costs nothing per request and needs no disk. A
    restart forgets it, which is fine for limits that exist to slow a script,
    not to keep records. Memory is bounded: the oldest keys are dropped first.
    """

    def __init__(self, limit: int, window: float, max_keys: int = 5000):
        self.limit, self.window, self.max_keys = limit, window, max_keys
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> Optional[int]:
        """Record one hit. None if allowed, else seconds until the next one is."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                if len(self._hits) >= self.max_keys:
                    for k in list(self._hits)[: self.max_keys // 10 or 1]:
                        self._hits.pop(k, None)
                q = self._hits[key] = deque()
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(1, int(self.window - (now - q[0])) + 1)
            q.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class LoginGuard:
    """Slows password guessing to a crawl without ever locking anyone out for good.

      * 5 wrong passwords for one user ID from one address  -> that user ID is
        refused FROM THAT ADDRESS for 15 minutes. The same person on another PC,
        and the owner at the host, are unaffected, so a colleague mistyping cannot
        lock the firm out and a guesser cannot lock out somebody else.
      * 30 wrong passwords from one address, across any user IDs, in 15 minutes
        -> that address is refused for 15 minutes (a script trying many names).

    A correct password resets the count for that user ID and address. Nothing is
    permanent: every lock ends by itself.
    """

    MAX_FAILS = 5
    MAX_FAILS_PER_ADDRESS = 30
    WINDOW = 15 * 60
    LOCK = 15 * 60

    def __init__(self):
        self._lock = threading.Lock()
        self._fails: dict[tuple, deque] = {}
        self._locked: dict[tuple, float] = {}

    @staticmethod
    def _user(username: str) -> str:
        return str(username or "").strip().casefold()

    def _prune(self, now: float) -> None:
        for k in [k for k, until in self._locked.items() if until <= now]:
            self._locked.pop(k, None)
            self._fails.pop(k, None)
        if len(self._fails) > 20000:                  # bounded, whatever happens
            for k in list(self._fails)[:2000]:
                self._fails.pop(k, None)

    def retry_after(self, username: str, ip: str) -> Optional[int]:
        """Seconds until this sign-in may be tried, or None if it may be now."""
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            waits = [self._locked.get((self._user(username), ip)),
                     self._locked.get(("*", ip))]
            waits = [w - now for w in waits if w and w > now]
            return int(max(waits)) + 1 if waits else None

    def failed(self, username: str, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            for key, limit in (((self._user(username), ip), self.MAX_FAILS),
                               (("*", ip), self.MAX_FAILS_PER_ADDRESS)):
                q = self._fails.setdefault(key, deque())
                while q and now - q[0] >= self.WINDOW:
                    q.popleft()
                q.append(now)
                if len(q) >= limit:
                    self._locked[key] = now + self.LOCK
                    log.warning("sign-in paused for 15 minutes after %d wrong passwords (%s)",
                                len(q), "one address" if key[0] == "*" else "one user ID")

    def succeeded(self, username: str, ip: str) -> None:
        with self._lock:
            key = (self._user(username), ip)
            self._fails.pop(key, None)
            self._locked.pop(key, None)

    def forget_user(self, username: str) -> None:
        """A new password was set: earlier wrong guesses no longer mean anything."""
        u = self._user(username)
        with self._lock:
            for k in [k for k in list(self._fails) if k[0] == u]:
                self._fails.pop(k, None)
            for k in [k for k in list(self._locked) if k[0] == u]:
                self._locked.pop(k, None)

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()
            self._locked.clear()


login_guard = LoginGuard()

# Public routes that cost something (a call to the supplier, a log line, a licence
# check). Generous for a person, useless for a script.
forgot_limiter = RateLimiter(limit=3, window=3600)          # per address, per hour
activation_limiter = RateLimiter(limit=20, window=3600)     # per address, per hour
client_error_limiter = RateLimiter(limit=10, window=60)     # per address, per minute
model_refresh_limiter = RateLimiter(limit=6, window=60)     # per user, per minute


def client_ip(request_or_scope) -> str:
    """The connecting address. Never a forwarded header: nothing sits in front of
    this app, so a header claiming another address is just something a client
    typed."""
    scope = getattr(request_or_scope, "scope", request_or_scope)
    client = scope.get("client") if isinstance(scope, dict) else None
    return str(client[0]) if client else ""


def is_loopback(ip: str) -> bool:
    if ip in ("localhost", "testclient"):
        return True
    try:
        a = ipaddress.ip_address(ip)
        if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
            a = a.ipv4_mapped
        return a.is_loopback
    except ValueError:
        return False


# --------------------------------------------------------------------------- #
# Which addresses this app answers to (DNS rebinding)
# --------------------------------------------------------------------------- #
#
# A web page on the internet can point its own domain name at 127.0.0.1 or at this
# PC's LAN address, and then talk to ParaIQ "as itself" from a paraplanner's
# browser. The one thing it cannot change is the name in the address bar, which
# reaches us as the Host header. So a request is answered only when that name is
# one this PC really has. Every way an office reaches the app today keeps working:
#
#   localhost, any IP address               http://localhost:8000, http://192.168.1.20:8000
#   a single-word name                      http://reception-pc:8000
#   a private network name                  ...local, .lan, .home, .internal, .corp ...
#   this PC's own full name                 http://pc01.firm.co.uk:8000
#   anything the owner adds                 Settings > Network names
#
# What is refused is an internet domain this PC is not called -- which is exactly
# what a rebinding attack has to use, since nobody can register a ".local" name.

_PRIVATE_SUFFIXES = (".local", ".lan", ".home", ".internal", ".intranet", ".corp",
                     ".localdomain", ".home.arpa", ".localhost", ".private", ".domain")

_own_names: set[str] = set()
_names_lock = threading.Lock()


def _learn_own_names() -> None:
    names = set()
    try:
        h = socket.gethostname()
        if h:
            names.add(h.lower().rstrip("."))
    except Exception:                                          # noqa: BLE001
        pass
    try:
        f = socket.getfqdn()
        if f:
            names.add(f.lower().rstrip("."))
    except Exception:                                          # noqa: BLE001
        pass
    with _names_lock:
        _own_names.update(names)


def start_learning_names() -> None:
    """Look up this PC's own names once, off the request path. getfqdn() can wait
    on DNS for seconds on a badly set-up network; nobody should wait for it."""
    threading.Thread(target=_learn_own_names, name="own-names", daemon=True).start()


def _configured_hosts() -> set[str]:
    try:
        from app.core import settings as st
        raw = str(st.get("PP_ALLOWED_HOSTS", "") or "")
    except Exception:                                          # noqa: BLE001
        return set()
    return {h.strip().lower().rstrip(".") for h in re.split(r"[,\s]+", raw) if h.strip()}


def split_host(host_header: str) -> str:
    """The name part of a Host header, lower case, without the port."""
    h = (host_header or "").strip().lower()
    if h.startswith("["):                                      # [IPv6]:port
        return h[1:h.find("]")] if "]" in h else h[1:]
    if h.count(":") == 1:
        h = h.split(":", 1)[0]
    return h.rstrip(".")


def host_allowed(host_header: str) -> bool:
    name = split_host(host_header)
    if not name:
        return True                     # HTTP/1.0 and some tools send none; nothing to rebind
    if name == "localhost":
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    if "." not in name:
        return True
    if name.endswith(_PRIVATE_SUFFIXES):
        return True
    with _names_lock:
        if name in _own_names:
            return True
    return name in _configured_hosts()


# --------------------------------------------------------------------------- #
# The page's Content-Security-Policy
# --------------------------------------------------------------------------- #
#
# The backstop behind the chat's own HTML cleaning: even if a model reply carried
# something that got through, the browser itself refuses to run a script that is
# not part of the app, and refuses to send anything to another website -- no
# images, no fetches, no forms. That is what stops a prompt-injected reply from
# quietly sending client data out of the page.
#
#   script-src   the app's own files, plus the page's one inline start-up check,
#                allowed by its exact hash (read from the built page, so editing
#                that script can never silently break the app)
#   style-src    'unsafe-inline' is needed: diagrams and charts are drawn with
#                inline styles. Styles cannot run code, and the image and
#                connection rules below stop a style from fetching anything.
#   img-src      own files, data: and blob: only -- no image from the internet
#   connect-src  this app only
#   frame-*      the document preview is an <iframe> of this same app

_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S | re.I)
_csp_cache: dict = {"key": None, "value": None}


def _script_hashes(index_html: Path) -> list[str]:
    try:
        text = index_html.read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for body in _INLINE_SCRIPT.findall(text):
        digest = hashlib.sha256(body.encode("utf-8")).digest()
        out.append("'sha256-" + base64.b64encode(digest).decode("ascii") + "'")
    return out


def content_security_policy(index_html: Optional[Path]) -> str:
    key = None
    if index_html is not None:
        try:
            st = index_html.stat()
            key = (str(index_html), st.st_mtime_ns, st.st_size)
        except OSError:
            key = None
    if key is not None and _csp_cache["key"] == key:
        return _csp_cache["value"]
    hashes = _script_hashes(index_html) if index_html is not None else []
    value = "; ".join([
        "default-src 'self'",
        "script-src " + " ".join(["'self'", *hashes]),
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "media-src 'self' blob:",
        "worker-src 'self' blob:",
        "frame-src 'self' blob:",
        "frame-ancestors 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    ])
    _csp_cache.update(key=key, value=value)
    return value


# Sent on every response. None of these change how the app works for anyone; each
# one removes a way for another website to use the app against its own users.
BASE_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"referrer-policy", b"same-origin"),
    (b"permissions-policy",
     b"camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), "
     b"bluetooth=(), hid=(), midi=(), interest-cohort=()"),
    (b"x-permitted-cross-domain-policies", b"none"),
]


# --------------------------------------------------------------------------- #
# The gate every request passes
# --------------------------------------------------------------------------- #

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _path_is_sane(path: str) -> bool:
    """A URL path with nothing in it that could walk out of a folder."""
    if "\x00" in path or "\\" in path:
        return False
    parts = path.split("/")
    if any(p in ("..", ".") for p in parts[1:]):
        return False
    if path.startswith("//"):
        return False
    return True


def _origin_host(origin: str) -> Optional[str]:
    """`host[:port]` of an Origin/Referer value, lower case; None if unreadable."""
    m = re.match(r"^[a-z][a-z0-9+.-]*://([^/?#]+)", (origin or "").strip().lower())
    return m.group(1) if m else None


def _plain(status: int, text: str, headers: Iterable = ()):
    body = text.encode("utf-8")
    return ({"type": "http.response.start", "status": status,
             "headers": [(b"content-type", b"text/plain; charset=utf-8"),
                         (b"content-length", str(len(body)).encode()),
                         (b"cache-control", b"no-store"), *BASE_HEADERS, *headers]},
            {"type": "http.response.body", "body": body})


class SecurityMiddleware:
    """Refuses what should never reach a route, and adds the protective headers.

    `index_html` is the built page, read only to hash its inline script.
    `dev_origins` are the extra origins allowed to send state-changing requests
    (the Vite dev server); in production the page and the API share one origin.
    """

    def __init__(self, app, index_html: Optional[Path] = None,
                 dev_origins: Iterable[str] = ()):
        self.app = app
        self.index_html = index_html
        self.dev_hosts = {h for h in (_origin_host(o) for o in dev_origins) if h}

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "") or ""
        method = scope.get("method", "GET")
        headers = {}
        for k, v in scope.get("headers", []):
            if k in (b"host", b"origin", b"referer", b"content-length", b"content-type",
                     b"cookie"):
                headers[k.decode("latin1")] = v.decode("latin1")

        # 1. A path that tries to climb out of a folder is never a real request.
        if not _path_is_sane(path):
            for m in _plain(400, "Bad request."):
                await send(m)
            return

        # 2. Only addresses this PC really has (DNS rebinding).
        if not host_allowed(headers.get("host", "")):
            log.warning("refused a request for an unrecognised address: %s",
                        split_host(headers.get("host", ""))[:80])
            for m in _plain(421, "ParaIQ does not recognise the address used to reach it.\n"
                                 "Open it by this PC's name or IP address, or ask the firm "
                                 "owner to add this name under Settings > Network names."):
                await send(m)
            return

        # 3. A state-changing request must come from this app's own page (CSRF).
        #    A request with no Origin and no Referer is not from a web page (the
        #    desktop pets, a script on this PC); browsers always send one of them
        #    on a cross-site POST.
        if method in _UNSAFE_METHODS:
            own = (headers.get("host", "") or "").strip().lower()
            origin = headers.get("origin")
            src = None
            if origin is not None:
                src = "null" if origin.strip().lower() == "null" else _origin_host(origin)
            elif headers.get("referer"):
                src = _origin_host(headers["referer"])
            if src is not None and src != own and src not in self.dev_hosts:
                log.warning("refused a %s from another site (%s) to %s",
                            method, str(src)[:80], path[:80])
                for m in _plain(403, "This request did not come from ParaIQ's own page, "
                                     "so it was refused."):
                    await send(m)
                return

        # 4. No request bigger than it could ever need to be (see MAX_BODY_BYTES).
        limit = None
        if method in _UNSAFE_METHODS:
            limit = self._body_limit(headers)
            declared = headers.get("content-length", "").strip()
            if declared:
                if not declared.isdigit() or int(declared) > limit:
                    for m in _too_large(limit):
                        await send(m)
                    return

        index_html = self.index_html
        state = {"too_big": False, "replaced": False}

        if limit is not None:
            seen = {"n": 0}
            inner_receive = receive

            async def receive():
                # Counted as it arrives, for a request that did not say its size
                # (or lied about it). Past the limit the app is told the client
                # went away, and the answer is replaced by a plain 413 below.
                message = await inner_receive()
                if message.get("type") == "http.request":
                    seen["n"] += len(message.get("body", b"") or b"")
                    if seen["n"] > limit:
                        state["too_big"] = True
                        return {"type": "http.disconnect"}
                return message

        async def send_with_headers(message):
            if state["too_big"]:
                # Whatever the app was about to say ("could not parse the body"),
                # the true answer is that the request was too large.
                if not state["replaced"]:
                    state["replaced"] = True
                    for m in _too_large(limit):
                        await send(m)
                return
            if message.get("type") == "http.response.start":
                hdrs = list(message.get("headers", []))
                have = {k.lower() for k, _ in hdrs}
                for k, v in BASE_HEADERS:
                    if k not in have:
                        hdrs.append((k, v))
                ctype = next((v for k, v in hdrs if k.lower() == b"content-type"), b"")
                if ctype.lower().startswith(b"text/html") and \
                        b"content-security-policy" not in have:
                    hdrs.append((b"content-security-policy",
                                 content_security_policy(index_html).encode("latin1")))
                message = {**message, "headers": hdrs}
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            if state["too_big"] and not state["replaced"]:
                state["replaced"] = True
                for m in _too_large(limit):
                    await send(m)
                return
            raise

    @staticmethod
    def _body_limit(headers: dict) -> int:
        """How big this request may be: see MAX_BODY_BYTES."""
        if not headers.get("content-type", "").lower().startswith("multipart/"):
            return MAX_BODY_BYTES
        # A file upload. Signed in, it may be large; otherwise it is refused
        # before the server writes any of it to disk. One indexed lookup, and
        # only for uploads, which are rare.
        try:
            from http.cookies import SimpleCookie
            from app.routers.auth import COOKIE_NAME
            from app.services import auth
            jar = SimpleCookie()
            jar.load(headers.get("cookie", ""))
            token = jar[COOKIE_NAME].value if COOKIE_NAME in jar else ""
            if token and auth.user_for_token(token) is not None:
                return MAX_UPLOAD_REQUEST_BYTES
        except Exception:                                      # noqa: BLE001
            pass
        return MAX_ANON_UPLOAD_BYTES


def _too_large(limit: Optional[int]):
    mb = (limit or 0) / (1024 * 1024)
    size = f"{mb:,.0f} MB" if mb >= 1 else f"{(limit or 0) // 1024} KB"
    return _plain(413, f"This request is larger than ParaIQ accepts ({size}), so it was "
                       "not read. If you were uploading files, sign in first, and send "
                       "fewer or smaller files at a time.")
