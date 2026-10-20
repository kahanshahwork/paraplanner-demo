"""
Knowing how every install is doing, without anyone at the firm doing anything.

WHAT THIS IS FOR
When a firm says "it is slow" or "I cannot see the new screens", the only
honest first answer used to be "please send us a screenshot of Settings". This
module is the answer that needs nothing from them. It records, locally, who
signed in, when the app started, what changed and what broke, and it describes
the machine's health in one small snapshot. telemetry.py sends all of it to the
control plane in requests that were being made anyway.

WHAT NEVER LEAVES, BECAUSE IT IS DECIDED HERE
  * No usernames, passwords, client names, case names, file names, document or
    CCM text, prompts or replies. People are opaque ids. Every string that came
    from an exception passes through scrub.py first.
  * Failed sign-ins carry a count and a browser family, never the name tried.
  * A support bundle (logs and all) leaves ONLY when the admin panel asked for it
    by a one-time token, and is scrubbed the same way.

IT MUST NEVER BREAK THE APP
Every public function here swallows its own errors. A bug in the recorder must
not become a failed login or a failed run.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from app.core import settings as _settings
from app.services import scrub as _scrub
from app.version import APP_VERSION

log = logging.getLogger("paraplanner.fleet")

START_TIME = time.time()

OPS_KINDS = {"session.login", "session.login_failed", "session.logout",
             "app.start", "change.applied", "install.check",
             "terms.accepted", "password.reset"}
ERROR_KINDS = {"server", "ui", "run", "install"}

UI_EPOCH_KEY = "PP_UI_EPOCH"
TELEMETRY_LEVEL_KEY = "PP_TELEMETRY_LEVEL"
LAST_VERSION_KEY = "PP_LAST_RUN_VERSION"
LAST_DIAG_KEY = "PP_LAST_DIAG_TOKEN"
DIAG_UNTIL_KEY = "PP_DIAG_UNTIL"          # supplier-set diagnostic mode for THIS install
CAP_KEY = "PP_TEL_CAP"
# WHAT ONE INSTALL MAY SEND PER DAY (operations and error groups; usage is never
# capped - it is the bill). A normal firm sends a few dozen. The cap is a fuse for
# a crash loop or a bug, so one sick PC cannot spend the whole fleet's free-tier
# allowance. Diagnostic mode raises it tenfold for the hours the supplier asks.
OPS_CAP_PER_DAY = 300
ERRORS_CAP_PER_DAY = 100
DIAG_CAP_FACTOR = 10

LOCAL_OPS_KEEP_DAYS = 30
LOCAL_ERRORS_KEEP = 300


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _db():
    from app.storage import db
    return db


# =========================================================================== #
# The screen build: what the SERVER has, and what each browser says it has
# =========================================================================== #

def _dist_dir() -> Path:
    from app.core.settings import BASE_DIR
    return BASE_DIR.parent / "frontend" / "dist"


_build_cache: dict = {"mtime": None, "data": {}}


def build_info() -> dict:
    """The contents of frontend/dist/build.json, re-read when the file changes."""
    p = _dist_dir() / "build.json"
    try:
        m = p.stat().st_mtime
    except OSError:
        _build_cache.update(mtime=None, data={})
        return {}
    if _build_cache["mtime"] != m:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            _build_cache.update(mtime=m, data=data if isinstance(data, dict) else {})
        except Exception:                                      # noqa: BLE001
            _build_cache.update(mtime=m, data={})
    return dict(_build_cache["data"])


def ui_build() -> str:
    """The id of the screen files this server will hand out. '' if unknown."""
    return str(build_info().get("ui_build") or "")


def ui_epoch() -> str:
    """Set from the admin panel. A change tells open screens to reload once."""
    return str(_settings.get(UI_EPOCH_KEY, "") or "")


_UI_LABEL = re.compile(r"[^A-Za-z0-9.+_\-]")


def clean_ui_label(value: Optional[str]) -> str:
    return _UI_LABEL.sub("", str(value or ""))[:40]


# client key -> (label, last seen epoch seconds, browser, via)
_clients: dict = {}
_clients_lock = threading.Lock()
# Two hours, not a day. A stale tab that is in use makes requests all the time and
# stays listed; one the person has since fixed drops off instead of raising an
# alarm for a day after the problem is gone.
CLIENT_WINDOW_S = 2 * 3600
CLIENT_CAP = 200


def browser_family(ua: str) -> str:
    u = ua or ""
    if "Edg/" in u or "Edge/" in u:
        return "edge"
    if "OPR/" in u or "Opera" in u:
        return "opera"
    if "Firefox/" in u:
        return "firefox"
    if "Chrome/" in u or "CriOS/" in u:
        return "chrome"
    if "Safari/" in u:
        return "safari"
    return "other"


def is_local(ip: str) -> bool:
    return ip in ("127.0.0.1", "::1", "localhost", "testclient") or ip.startswith("::ffff:127.")


def note_client(ip: str, ua: str, header: Optional[str]) -> None:
    """Remember which screen build a browser is running. Browsers only.

    A request with no X-ParaIQ-UI header from a real browser is a screen older
    than 0.7.14 — counted as 'legacy', which is the very thing we need to see.
    """
    try:
        if "Mozilla" not in (ua or ""):
            return
        label = clean_ui_label(header) or "legacy"
        # The label is part of the key: one browser holding an old tab and a new
        # tab is TWO things to know about, not one flipping between them.
        key = hashlib.sha1(f"{ip}|{ua}|{label}".encode("utf-8", "replace")).hexdigest()[:12]
        now = time.time()
        with _clients_lock:
            _clients[key] = (label, now, browser_family(ua),
                             "local" if is_local(ip) else "lan")
            if len(_clients) > CLIENT_CAP:
                for k, _ in sorted(_clients.items(), key=lambda kv: kv[1][1])[:20]:
                    _clients.pop(k, None)
    except Exception:                                          # noqa: BLE001
        pass


def ui_seen() -> dict:
    """How many distinct browser screens, recently, run which screen build."""
    served = ui_build()
    now = time.time()
    cur = other = legacy = 0
    builds: list = []
    with _clients_lock:
        for key, (label, ts, _b, _v) in list(_clients.items()):
            if now - ts > CLIENT_WINDOW_S:
                _clients.pop(key, None)
                continue
            if label == "legacy":
                legacy += 1
            elif served and label == served:
                cur += 1
            else:
                other += 1
                if label not in builds and len(builds) < 5:
                    builds.append(label)
    return {"current": cur, "other": other, "legacy": legacy, "builds": builds}


def reset_clients() -> None:
    with _clients_lock:
        _clients.clear()


# =========================================================================== #
# Local records: operations and errors
# =========================================================================== #

# Keys whose values come from the app itself (a version, a build id, a browser
# family) and are therefore not free text. They are limited to a safe alphabet
# instead of being scrubbed, because scrubbing would mangle "0.7.14+2610191200".
_PLAIN_KEYS = {"ui", "v", "py", "browser", "via", "what", "from", "to", "status",
               "integrity"}


def _json_detail(detail: Optional[dict]) -> Optional[str]:
    if not detail:
        return None
    clean = {}
    for k, v in list(detail.items())[:12]:
        if isinstance(v, str) and k in _PLAIN_KEYS:
            clean[str(k)[:30]] = clean_ui_label(v)
        elif isinstance(v, str):
            clean[str(k)[:30]] = _scrub.scrub(v, 80)
        elif isinstance(v, (int, float, bool)) or v is None:
            clean[str(k)[:30]] = v
        elif isinstance(v, (list, tuple)):
            clean[str(k)[:30]] = [_scrub.scrub(x, 60) if isinstance(x, str) else x
                                  for x in list(v)[:10]]
    text = json.dumps(clean, separators=(",", ":"))
    return text[:400]


def record_ops(kind: str, *, team_id: Optional[str] = None,
               user_id: Optional[str] = None, role: Optional[str] = None,
               ok: bool = True, detail: Optional[dict] = None) -> None:
    """Write one operation to the local queue. Never raises."""
    try:
        if kind not in OPS_KINDS:
            return
        with _db().tx() as cx:
            cx.execute(
                "INSERT INTO ops_events (ts, kind, team_id, user_id, role, ok, detail)"
                " VALUES (?,?,?,?,?,?,?)",
                (_now_iso(), kind, team_id, user_id, role, 1 if ok else 0,
                 _json_detail(detail)))
        _wake_sender()
    except Exception as exc:                                   # noqa: BLE001
        log.debug("ops event not recorded (%s)", exc)


def _wake_sender() -> None:
    try:
        from app.services import telemetry
        if telemetry.enabled():
            telemetry._ensure_worker()
    except Exception:                                          # noqa: BLE001
        pass


# Failed sign-ins in a burst are ONE row with a count, not one row per guess.
_fail_state: dict = {}
_FAIL_WINDOW_S = 600


def record_login_failed(ip: str, ua: str) -> None:
    try:
        via = "local" if is_local(ip) else "lan"
        browser = browser_family(ua)
        key = (via, browser)
        now = time.time()
        st = _fail_state.get(key)
        if st and now - st["t0"] < _FAIL_WINDOW_S:
            st["n"] += 1
            with _db().tx() as cx:
                cur = cx.execute(
                    "UPDATE ops_events SET detail = ? WHERE id = ? AND sent_at IS NULL",
                    (json.dumps({"n": st["n"], "via": via, "browser": browser}),
                     st["id"]))
                if cur.rowcount:
                    return
        with _db().tx() as cx:
            cur = cx.execute(
                "INSERT INTO ops_events (ts, kind, ok, detail) VALUES (?,?,?,?)",
                (_now_iso(), "session.login_failed", 0,
                 json.dumps({"n": 1, "via": via, "browser": browser})))
            _fail_state[key] = {"t0": now, "n": 1, "id": cur.lastrowid}
        _wake_sender()
    except Exception as exc:                                   # noqa: BLE001
        log.debug("failed login not recorded (%s)", exc)


def record_login(user, ip: str, ua: str, ui: Optional[str]) -> None:
    """A successful sign-in. `user` is an auth.User; only opaque ids are kept."""
    try:
        record_ops("session.login", team_id=getattr(user, "team_id", None),
                   user_id=getattr(user, "user_id", None),
                   role=getattr(user, "role", None),
                   detail={"browser": browser_family(ua),
                           "via": "local" if is_local(ip) else "lan",
                           "ui": clean_ui_label(ui) or "legacy"})
    except Exception:                                          # noqa: BLE001
        pass


def record_change(what: str, *, user=None, detail: Optional[dict] = None) -> None:
    """Something was changed by a person: an account, a setting. Names of
    settings, never their values."""
    try:
        d = {"what": what}
        if detail:
            d.update(detail)
        record_ops("change.applied", team_id=getattr(user, "team_id", None),
                   user_id=getattr(user, "user_id", None),
                   role=getattr(user, "role", None), detail=d)
    except Exception:                                          # noqa: BLE001
        pass


_err_times: deque = deque(maxlen=200)


def record_error(kind: str, where: str, cls: str, message: str = "",
                 ui: Optional[str] = None) -> Optional[str]:
    """Count one error against its fingerprint. Returns the fingerprint."""
    try:
        now = time.time()
        _err_times.append(now)
        if len(_err_times) >= 120 and now - _err_times[0] < 60:
            return None                         # a storm: the counter we have is enough
        kind = kind if kind in ERROR_KINDS else "server"
        where = str(where or "")[:120]
        cls = _scrub.scrub(cls, 80)
        msg = _scrub.scrub(message, 200)
        fp = _scrub.fingerprint(kind, where, cls, msg)
        ts = _now_iso()
        with _db().tx() as cx:
            cx.execute(
                """INSERT INTO error_log (fp, kind, where_at, cls, message,
                                          app_version, ui_build, first_seen,
                                          last_seen, count, unsent_n)
                   VALUES (?,?,?,?,?,?,?,?,?,1,1)
                   ON CONFLICT(fp) DO UPDATE SET
                     last_seen = excluded.last_seen,
                     count = error_log.count + 1,
                     unsent_n = error_log.unsent_n + 1,
                     message = excluded.message,
                     ui_build = excluded.ui_build""",
                (fp, kind, where, cls, msg, APP_VERSION,
                 clean_ui_label(ui) or ui_build(), ts, ts))
        _wake_sender()
        return fp
    except Exception as exc:                                   # noqa: BLE001
        log.debug("error not recorded (%s)", exc)
        return None


def purge_local() -> None:
    """Bound the local tables. Sent rows older than a month, errors beyond 300."""
    try:
        cutoff = (_now() - timedelta(days=LOCAL_OPS_KEEP_DAYS)).isoformat()
        with _db().tx() as cx:
            cx.execute("DELETE FROM ops_events WHERE sent_at IS NOT NULL AND ts < ?",
                       (cutoff,))
            cx.execute(
                "DELETE FROM error_log WHERE fp NOT IN "
                "(SELECT fp FROM error_log ORDER BY last_seen DESC LIMIT ?)",
                (LOCAL_ERRORS_KEEP,))
    except Exception as exc:                                   # noqa: BLE001
        log.debug("local purge skipped (%s)", exc)


# ---- what telemetry.py sends, and how it marks it sent ---------------------- #

def pending_ops(limit: int = 60) -> list:
    try:
        rows = _db().conn().execute(
            "SELECT id, ts, kind, team_id, user_id, role, ok, detail FROM ops_events "
            "WHERE sent_at IS NULL ORDER BY id LIMIT ?", (limit,)).fetchall()
    except Exception:                                          # noqa: BLE001
        return []
    out = []
    for r in rows:
        try:
            detail = json.loads(r["detail"]) if r["detail"] else {}
        except Exception:                                      # noqa: BLE001
            detail = {}
        out.append({"_id": r["id"], "kind": r["kind"], "ts": _epoch(r["ts"]),
                    "team_id": r["team_id"], "user_id": r["user_id"],
                    "role": r["role"], "ok": bool(r["ok"]), "detail": detail})
    return out


def mark_ops_sent(ids: list) -> None:
    if not ids:
        return
    try:
        with _db().tx() as cx:
            cx.execute("UPDATE ops_events SET sent_at = ? WHERE id IN (%s)"
                       % ",".join("?" * len(ids)), [_now_iso(), *ids])
    except Exception:                                          # noqa: BLE001
        pass


def pending_errors(limit: int = 30) -> list:
    try:
        rows = _db().conn().execute(
            "SELECT fp, kind, where_at, cls, message, app_version, ui_build, unsent_n "
            "FROM error_log WHERE unsent_n > 0 ORDER BY last_seen DESC LIMIT ?",
            (limit,)).fetchall()
    except Exception:                                          # noqa: BLE001
        return []
    return [{"fp": r["fp"], "kind": r["kind"], "where": r["where_at"],
             "cls": r["cls"], "message": r["message"], "v": r["app_version"],
             "ui": r["ui_build"], "n": r["unsent_n"]} for r in rows]


def mark_errors_sent(sent: list) -> None:
    """Take away exactly what was sent; occurrences recorded meanwhile stay."""
    if not sent:
        return
    try:
        with _db().tx() as cx:
            for e in sent:
                cx.execute("UPDATE error_log SET unsent_n = MAX(0, unsent_n - ?) "
                           "WHERE fp = ?", (int(e.get("n") or 0), e["fp"]))
    except Exception:                                          # noqa: BLE001
        pass


def _epoch(ts: str) -> float:
    try:
        return datetime.fromisoformat(ts).timestamp()
    except Exception:                                          # noqa: BLE001
        return time.time()


def counts_24h() -> dict:
    cutoff = (_now() - timedelta(hours=24)).isoformat()
    out = {"logins_24h": 0, "failed_24h": 0, "errors_24h": 0}
    try:
        cx = _db().conn()
        for r in cx.execute(
                "SELECT kind, COUNT(*) AS n, SUM(CASE WHEN kind='session.login_failed' "
                "THEN 1 ELSE 0 END) AS f FROM ops_events WHERE ts >= ? "
                "AND kind IN ('session.login','session.login_failed') GROUP BY kind",
                (cutoff,)):
            if r["kind"] == "session.login":
                out["logins_24h"] = r["n"]
            else:
                out["failed_24h"] = r["n"]
        row = cx.execute("SELECT COUNT(*) AS n FROM error_log WHERE last_seen >= ?",
                         (cutoff,)).fetchone()
        out["errors_24h"] = int(row["n"]) if row else 0
    except Exception:                                          # noqa: BLE001
        pass
    return out


# =========================================================================== #
# Install integrity
# =========================================================================== #

_integrity: dict = {"status": "unknown", "bad_count": 0, "bad": [], "checked": 0}


def app_root() -> Path:
    from app.core.settings import BASE_DIR
    return BASE_DIR.parent


def run_integrity_check() -> dict:
    """Verify the install against its manifest, remember the answer, log it."""
    global _integrity
    try:
        from app.services import install_check
        result = install_check.verify(app_root())
    except Exception as exc:                                   # noqa: BLE001
        result = {"status": "unknown", "reason": f"check failed ({exc})",
                  "bad_count": 0, "bad": [], "checked": 0}
    _integrity = result
    try:
        record_ops("install.check", ok=result["status"] != "bad",
                   detail={"status": result["status"],
                           "checked": result.get("checked", 0),
                           "bad": result.get("bad_count", 0),
                           "files": [b["file"] for b in result.get("bad", [])[:6]]})
        if result["status"] == "bad":
            record_error("install", "install_check", "IntegrityMismatch",
                         f"{result.get('bad_count', 0)} file(s) differ from the build")
    except Exception:                                          # noqa: BLE001
        pass
    return result


def integrity() -> dict:
    return dict(_integrity)


# =========================================================================== #
# The machine: cheap facts now, slow facts once in the background
# =========================================================================== #

_probe: dict = {"security": None, "tls_inspected": None, "tls_issuer": None,
                "done": False}
_clock_skew_s: Optional[int] = None


def note_server_date(date_header: Optional[str]) -> None:
    """Our clock against the control plane's, from the Date header of a reply."""
    global _clock_skew_s
    try:
        from email.utils import parsedate_to_datetime
        if not date_header:
            return
        server = parsedate_to_datetime(date_header)
        _clock_skew_s = int(round((_now() - server).total_seconds()))
    except Exception:                                          # noqa: BLE001
        pass


def _run_hidden(args: list, timeout: float) -> str:
    flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                             creationflags=flags)
        return out.stdout or ""
    except Exception:                                          # noqa: BLE001
        return ""


def _detect_security() -> list:
    if platform.system() != "Windows":
        return []
    ps = ("Get-CimInstance -Namespace root/SecurityCenter2 "
          "-ClassName AntivirusProduct | Select-Object -ExpandProperty displayName")
    text = _run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], 12)
    names = []
    for line in text.splitlines():
        n = line.strip()[:40]
        if n and n not in names:
            names.append(n)
    return names[:5]


_PUBLIC_ISSUERS = ("cloudflare", "google trust", "let's encrypt", "digicert",
                   "sectigo", "globalsign", "amazon", "microsoft", "comodo",
                   "baltimore", "isrg", "usertrust", "entrust", "godaddy")


def _tls_issuer(host: str, port: int = 443) -> Optional[str]:
    try:
        import socket
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=6) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as tls:
                cert = tls.getpeercert()
        issuer = {}
        for rdn in cert.get("issuer", ()):
            for k, v in rdn:
                issuer[k] = v
        return (issuer.get("organizationName") or issuer.get("commonName") or "")[:40]
    except Exception:                                          # noqa: BLE001
        return None


def _run_probes() -> None:
    try:
        _probe["security"] = _detect_security()
    except Exception:                                          # noqa: BLE001
        _probe["security"] = []
    try:
        from urllib.parse import urlparse
        url = str(_settings.get("PP_CONTROL_URL", "") or "")
        host = urlparse(url).hostname if url else None
        if host and url.startswith("https"):
            issuer = _tls_issuer(host)
            _probe["tls_issuer"] = issuer
            if issuer is not None:
                _probe["tls_inspected"] = not any(
                    p in issuer.lower() for p in _PUBLIC_ISSUERS)
    except Exception:                                          # noqa: BLE001
        pass
    _probe["done"] = True


def start_probes() -> None:
    threading.Thread(target=_run_probes, name="fleet-probes", daemon=True).start()


_slow_cache: dict = {"at": 0.0, "data": {}}


def _ram_gb() -> Optional[int]:
    try:
        if platform.system() == "Windows":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return int(round(m.ullTotalPhys / 2**30))
        return int(round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30))
    except Exception:                                          # noqa: BLE001
        return None


def _proxy_in_use() -> bool:
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        if os.environ.get(k):
            return True
    try:
        if platform.system() == "Windows":
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
                return bool(winreg.QueryValueEx(k, "ProxyEnable")[0])
    except Exception:                                          # noqa: BLE001
        pass
    return False


def _office() -> dict:
    try:
        from app.services import office_bridge
        a = office_bridge.available()
        apps = a.get("apps")
        if isinstance(apps, dict):
            return {k: bool(v) for k, v in apps.items()}
        return {"reason": str(a.get("reason") or "")[:30]}
    except Exception:                                          # noqa: BLE001
        return {}


def _kit() -> dict:
    try:
        from app.services import kit_client
        mem = getattr(kit_client, "_memory", {}) or {}
        versions = {k: str((v or {}).get("version") or "")[:20] for k, v in mem.items()}
        return {"ok": True if versions else None, "versions": versions}
    except Exception:                                          # noqa: BLE001
        return {"ok": None, "versions": {}}


def _slow_facts() -> dict:
    now = time.time()
    if now - _slow_cache["at"] < 600 and _slow_cache["data"]:
        return _slow_cache["data"]
    try:
        free = shutil.disk_usage(str(_settings.DATA_ROOT)).free / 2**30
    except Exception:                                          # noqa: BLE001
        free = None
    data = {
        "os": f"{platform.system()} {platform.release()}"[:40],
        "arch": platform.machine()[:12],
        "py": platform.python_version(),
        "ram_gb": _ram_gb(),
        "disk_free_gb": int(free) if free is not None else None,
        "office": _office(),
        "kit": _kit(),
        "proxy": _proxy_in_use(),
    }
    _slow_cache.update(at=now, data=data)
    return data


def _key_state() -> str:
    if not _settings.get("PP_KIT_API_KEY"):
        return "absent"
    try:
        from app.services import telemetry
        if telemetry._last_hello.get("status") in (401, 403):
            return "rejected"
    except Exception:                                          # noqa: BLE001
        pass
    return "ok"


def _lease_state() -> str:
    try:
        from app.services import lease
        st = lease.state()
        if st.get("locked"):
            return "expired" if st.get("status") in ("unknown", "active") else str(st["status"])
        return "active" if st.get("status") in ("unknown", "active") else str(st["status"])
    except Exception:                                          # noqa: BLE001
        return "active"


def _sessions() -> dict:
    out = {"active": 0, "last_login": ""}
    try:
        cx = _db().conn()
        r = cx.execute("SELECT COUNT(*) AS n FROM sessions WHERE expires_at > ?",
                       (_now_iso(),)).fetchone()
        out["active"] = int(r["n"]) if r else 0
        r = cx.execute("SELECT MAX(last_login_at) AS t FROM users").fetchone()
        # To the hour: a timestamp to the second would make the snapshot
        # different every time and defeat the control plane's change check.
        out["last_login"] = (r["t"] or "")[:13] if r else ""
    except Exception:                                          # noqa: BLE001
        pass
    return out


def health_snapshot() -> dict:
    """One small description of this install. Contains no client data.

    Kept stable on purpose: nothing in it changes second to second, because the
    control plane rewrites a row only when this differs from the last one.
    """
    snap: dict = {"v": APP_VERSION, "ui_build": ui_build()}
    try:
        ig = integrity()
        snap["integrity"] = ig.get("status", "unknown")
        snap["integrity_bad"] = int(ig.get("bad_count") or 0)
        snap["integrity_files"] = [b["file"] for b in (ig.get("bad") or [])[:8]]
        snap["ui_seen"] = ui_seen()
        c = counts_24h()
        snap["sessions"] = {**_sessions(), "logins_24h": c["logins_24h"],
                            "failed_24h": c["failed_24h"]}
        snap.update(_slow_facts())
        snap["key"] = _key_state()
        snap["lease"] = _lease_state()
        if _clock_skew_s is not None:
            snap["clock_skew_s"] = (_clock_skew_s // 5) * 5
        snap["security"] = _probe.get("security") or []
        snap["tls_inspected"] = _probe.get("tls_inspected")
        if _probe.get("tls_issuer"):
            snap["tls_issuer"] = _probe["tls_issuer"]
        snap["log_errors_24h"] = c["errors_24h"]
        snap["uptime_h"] = int((time.time() - START_TIME) // 3600)
        # WHY MIGHT THIS BE AN OLD BUILD? See install_facts.py.
        from app.services import install_facts as _facts
        snap["install"] = _facts.install_block(START_TIME)
        up = _facts.updater_status()
        if up:
            snap["updater"] = up
        cap = capped_today()
        if cap:
            snap["capped"] = cap
        if diag_active():
            snap["diag"] = {"until": int(diag_until()), "processes": _facts.diag_processes(_run_hidden)}
    except Exception as exc:                                   # noqa: BLE001
        log.debug("health snapshot partial (%s)", exc)
    return snap


def material_hash(snap: dict) -> str:
    """Hash of the parts whose change is worth a send between hourly hellos."""
    keys = ("v", "ui_build", "integrity", "integrity_bad", "key", "lease", "kit",
            "office", "disk_free_gb", "tls_inspected", "ui_seen", "capped")
    basis = {k: snap.get(k) for k in keys}
    basis["stale"] = (snap.get("install") or {}).get("stale")
    up = snap.get("updater") or {}
    basis["updater"] = [up.get("state"), up.get("installed_version"), up.get("last_outcome")]
    basis["diag"] = bool(snap.get("diag"))
    basis = json.dumps(basis, sort_keys=True, default=str)
    return hashlib.sha1(basis.encode()).hexdigest()


# =========================================================================== #
# Start-up record
# =========================================================================== #

def on_startup() -> None:
    """Record that the app started, and whether the version changed since last time."""
    try:
        from app.storage import db
        db.ensure_columns()
    except Exception:                                          # noqa: BLE001
        pass
    prev = str(_settings.get(LAST_VERSION_KEY, "") or "")
    result = run_integrity_check()
    record_ops("app.start", detail={"v": APP_VERSION, "ui": ui_build(),
                                    "integrity": result.get("status"),
                                    "py": platform.python_version()})
    if prev and prev != APP_VERSION:
        record_ops("change.applied",
                   detail={"what": "app.upgrade", "from": prev, "to": APP_VERSION})
    if prev != APP_VERSION:
        try:
            _settings.set_many({LAST_VERSION_KEY: APP_VERSION})
        except Exception:                                      # noqa: BLE001
            pass
    purge_local()
    start_probes()
    try:
        # Pick up the supplier's current terms once at start; after that a change
        # is noticed from the version on every control-plane reply.
        from app.services import legal as _legal
        threading.Thread(target=_legal.sync_from_supplier, name="terms-sync",
                         daemon=True).start()
    except Exception:                                          # noqa: BLE001
        pass


# =========================================================================== #
# What the control plane can ask us to do
# =========================================================================== #

def diag_until() -> float:
    try:
        return float(_settings.get(DIAG_UNTIL_KEY, 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def diag_active() -> bool:
    return diag_until() > time.time()


_cap: dict = {"day": "", "ops": 0, "errors": 0, "dropped_ops": 0, "dropped_errors": 0, "loaded": False}


def _cap_load() -> None:
    today = _now().strftime("%Y-%m-%d")
    if not _cap["loaded"]:
        try:
            saved = json.loads(str(_settings.get(CAP_KEY, "") or "{}"))
            if isinstance(saved, dict) and saved.get("day") == today:
                for k in ("ops", "errors", "dropped_ops", "dropped_errors"):
                    _cap[k] = int(saved.get(k) or 0)
        except Exception:                                      # noqa: BLE001
            pass
        _cap["loaded"] = True
    if _cap["day"] != today:
        if _cap["day"]:
            _cap.update(ops=0, errors=0, dropped_ops=0, dropped_errors=0)
        _cap["day"] = today


def cap_take(kind: str, items: list) -> tuple:
    """(allowed, dropped) - how much of `items` may be sent today. Never raises."""
    try:
        _cap_load()
        limit = (OPS_CAP_PER_DAY if kind == "ops" else ERRORS_CAP_PER_DAY) * (
            DIAG_CAP_FACTOR if diag_active() else 1)
        room = max(0, limit - _cap[kind])
        allowed, dropped = list(items[:room]), list(items[room:])
        if allowed or dropped:
            _cap[kind] += len(allowed)
            _cap["dropped_" + kind] += len(dropped)
            _settings.set_many({CAP_KEY: json.dumps({k: _cap[k] for k in
                                ("day", "ops", "errors", "dropped_ops", "dropped_errors")})})
        return allowed, dropped
    except Exception:                                          # noqa: BLE001
        return list(items), []


def capped_today() -> dict:
    try:
        _cap_load()
        out = {k: _cap["dropped_" + k] for k in ("ops", "errors") if _cap["dropped_" + k]}
        return out
    except Exception:                                          # noqa: BLE001
        return {}


def telemetry_level() -> str:
    lvl = str(_settings.get(TELEMETRY_LEVEL_KEY, "full") or "full")
    return lvl if lvl in ("full", "lean", "off") else "full"


def apply_commands(cmds: Any) -> None:
    """Act on the `commands` block of a reply from the control plane."""
    try:
        if not isinstance(cmds, dict):
            return
        changes = {}
        epoch = str(cmds.get("ui_epoch") or "")
        if epoch != ui_epoch():
            changes[UI_EPOCH_KEY] = epoch
        lvl = cmds.get("telemetry")
        if lvl in ("full", "lean", "off") and lvl != telemetry_level():
            changes[TELEMETRY_LEVEL_KEY] = lvl
        if changes:
            _settings.set_many(changes)
            record_ops("change.applied", detail={"what": "remote.config",
                                                 "keys": sorted(changes)})
        try:
            from app.services import legal as _legal
            _legal.note_remote_version(cmds.get("terms_version"))
        except Exception:                                      # noqa: BLE001
            pass
        dm = cmds.get("diag_mode")
        until = float(dm.get("until") or 0) if isinstance(dm, dict) else 0.0
        # at most 72 hours from now, whatever the reply says: a wrong clock or a
        # wrong reply cannot leave an install reporting heavily forever
        until = min(until, time.time() + 72 * 3600) if until > time.time() else 0.0
        if int(until) != int(diag_until()):
            _settings.set_many({DIAG_UNTIL_KEY: str(int(until)) if until else ""})
            record_ops("change.applied", detail={"what": "diag.on" if until else "diag.off"})
        token = str(cmds.get("diag") or "")
        if token and token != str(_settings.get(LAST_DIAG_KEY, "") or "") \
                and token not in _diag_inflight:
            _diag_inflight.add(token)
            threading.Thread(target=_upload_diag, args=(token,),
                             name="fleet-diag", daemon=True).start()
    except Exception as exc:                                   # noqa: BLE001
        log.debug("commands not applied (%s)", exc)


_diag_inflight: set = set()


def support_bundle() -> dict:
    """Everything a person would otherwise ask for over the phone, scrubbed."""
    from app.core.logsetup import tail
    snap = health_snapshot()
    bundle: dict = {
        "generated_at": _now_iso(), "health": snap,
        "integrity": integrity(),
        "settings_keys": sorted(k for k in (_settings.all_settings() or {}).keys())[:80]
        if hasattr(_settings, "all_settings") else [],
        "build": build_info(),
    }
    try:
        cx = _db().conn()
        bundle["errors"] = [dict(r) for r in cx.execute(
            "SELECT fp, kind, where_at, cls, message, app_version, ui_build, "
            "first_seen, last_seen, count FROM error_log ORDER BY last_seen DESC LIMIT 40")]
        bundle["ops"] = [dict(r) for r in cx.execute(
            "SELECT ts, kind, ok, detail FROM ops_events ORDER BY id DESC LIMIT 60")]
    except Exception:                                          # noqa: BLE001
        pass
    try:
        from app.services import telemetry
        bundle["telemetry"] = {"last_hello": _scrub_dict(telemetry._last_hello),
                               "last_send": _scrub_dict(telemetry._last_send),
                               "unsent": telemetry.unsent_count(),
                               "level": telemetry_level()}
    except Exception:                                          # noqa: BLE001
        pass
    text = _scrub.scrub_block(tail(400), 30000)
    bundle["log_tail"] = text
    # Keep the whole thing under what the control plane will accept.
    while len(json.dumps(bundle, default=str)) > 55000 and bundle["log_tail"]:
        bundle["log_tail"] = bundle["log_tail"][len(bundle["log_tail"]) // 4:]
    return bundle


def _scrub_dict(d: dict) -> dict:
    out = {}
    for k, v in (d or {}).items():
        out[str(k)] = _scrub.scrub(v, 160) if isinstance(v, str) else v
    return out


def _upload_diag(token: str) -> None:
    try:
        import httpx
        url = str(_settings.get("PP_CONTROL_URL", "")).rstrip("/")
        key = str(_settings.get("PP_KIT_API_KEY", ""))
        if not url or not key:
            return
        from app.services import telemetry
        r = httpx.post(f"{url}/v1/diag",
                       json={"install_id": telemetry.install_id(), "token": token,
                             "app_version": APP_VERSION, "bundle": support_bundle()},
                       headers={"Authorization": f"Bearer {key}",
                                "User-Agent": "paraplanner-app/1.0"},
                       timeout=30)
        # 200 = stored. 409 = nobody is waiting for it (already answered, or
        # withdrawn); either way do not offer it again.
        if r.status_code in (200, 409):
            _settings.set_many({LAST_DIAG_KEY: token})
            record_ops("change.applied", detail={"what": "diag.sent", "status": r.status_code})
    except Exception as exc:                                   # noqa: BLE001
        log.debug("support bundle not sent (%s)", exc)
    finally:
        _diag_inflight.discard(token)
