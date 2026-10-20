"""What this PC tells the supplier about itself.

Three things leave from here: a snapshot of the PC (version, files, network, who is
signed in), program problems (one `app.problem` event each, with the exact text), and
two rare records (terms accepted, password reset requested). Nothing here carries client
data. Every function swallows its own errors: reporting must never break a sign-in or a
run.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from app.core import settings as _settings
from app.services import net
from app.services import scrub as _scrub
from app.version import APP_VERSION

log = logging.getLogger("paraplanner.fleet")

START_TIME = time.time()

OPS_KINDS = {"terms.accepted", "password.reset"}
PROBLEM_CATS = {"install", "start", "screen", "server", "signin", "upload", "prepare",
                "licence", "res", "network", "disk", "office"}
PROBLEM_REPEAT_S = 600
PROBLEMS_PER_DAY = 60
LAST_VERSION_KEY = "PP_LAST_RUN_VERSION"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _db():
    from app.storage import db
    return db


# --------------------------------------------------------------------------- #
# The screen build, and which build each browser is running
# --------------------------------------------------------------------------- #

def _dist_dir() -> Path:
    from app.core.settings import BASE_DIR
    return BASE_DIR.parent / "frontend" / "dist"


_build_cache: dict = {"mtime": None, "data": {}}


def build_info() -> dict:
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
    return str(build_info().get("ui_build") or "")


_UI_LABEL = re.compile(r"[^A-Za-z0-9.+_\-]")


def clean_ui_label(value: Optional[str]) -> str:
    return _UI_LABEL.sub("", str(value or ""))[:40]


_clients: dict = {}
_clients_lock = threading.Lock()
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
    """Remember which screen build a browser says it runs (browsers only)."""
    try:
        if "Mozilla" not in (ua or ""):
            return
        label = clean_ui_label(header) or "legacy"
        key = hashlib.sha1(f"{ip}|{ua}|{label}".encode("utf-8", "replace")).hexdigest()[:12]
        now = time.time()
        with _clients_lock:
            _clients[key] = (label, now, browser_family(ua), "local" if is_local(ip) else "lan")
            if len(_clients) > CLIENT_CAP:
                for k, _ in sorted(_clients.items(), key=lambda kv: kv[1][1])[:20]:
                    _clients.pop(k, None)
    except Exception:                                          # noqa: BLE001
        pass


def ui_seen() -> dict:
    """How many distinct browsers, recently, run the current screens, older ones, or
    screens too old to say."""
    served = ui_build()
    now = time.time()
    cur = other = legacy = 0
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
    return {"current": cur, "other": other, "legacy": legacy}


def reset_clients() -> None:
    with _clients_lock:
        _clients.clear()


# --------------------------------------------------------------------------- #
# Who is signed in: the last request each person made
# --------------------------------------------------------------------------- #

_active: dict = {}
PRESENCE_WINDOW_S = 12 * 3600


def touch(user_id: Optional[str]) -> None:
    if not user_id:
        return
    now = time.time()
    if now - _active.get(user_id, 0) > 30:
        _active[user_id] = now


def signed_in() -> list:
    out = []
    try:
        rows = _db().conn().execute(
            "SELECT DISTINCT s.user_id AS user_id, u.last_login_at AS last_login_at "
            "FROM sessions s JOIN users u ON u.user_id = s.user_id "
            "WHERE s.expires_at > ? AND u.status = 'active'", (_now_iso(),)).fetchall()
        cutoff = time.time() - PRESENCE_WINDOW_S
        for r in rows:
            t = _active.get(r["user_id"], 0.0)
            if not t and r["last_login_at"]:
                try:
                    t = datetime.fromisoformat(r["last_login_at"]).timestamp()
                except ValueError:
                    t = 0.0
            if t >= cutoff:
                t = int(t // 600 * 600)
                out.append({"u": r["user_id"],
                            "t": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")})
    except Exception as exc:                                   # noqa: BLE001
        log.debug("signed-in list not read (%s)", exc)
    return sorted(out, key=lambda x: x["u"])[:30]


# --------------------------------------------------------------------------- #
# Program problems: one event each, exact text
# --------------------------------------------------------------------------- #

_seen_problems: dict = {}
_problem_day: dict = {"day": "", "n": 0}


def problem(cat: str, where: str, text: str, ui: Optional[str] = None,
            http: Optional[int] = None) -> bool:
    """Report that the program itself (not a model job) went wrong. Never raises."""
    try:
        cat = cat if cat in PROBLEM_CATS else "server"
        text = _scrub.scrub(text)
        where = str(where or "")[:120]
        key = (cat, where, text[:80])
        now = time.time()
        if now - _seen_problems.get(key, 0) < PROBLEM_REPEAT_S:
            return False
        today = _now().strftime("%Y-%m-%d")
        if _problem_day["day"] != today:
            _problem_day.update(day=today, n=0)
        if _problem_day["n"] >= PROBLEMS_PER_DAY:
            return False
        _problem_day["n"] += 1
        _seen_problems[key] = now
        if len(_seen_problems) > 400:
            for k in sorted(_seen_problems, key=_seen_problems.get)[:100]:
                _seen_problems.pop(k, None)
        meta = {"front": "app", "cat": cat, "where": where}
        if http:
            meta["http"] = int(http)
        if ui:
            meta["ui"] = clean_ui_label(ui)
        from app.services import telemetry
        telemetry.record("app.problem", ok=False, error=text, meta=meta)
        return True
    except Exception as exc:                                   # noqa: BLE001
        log.debug("problem not recorded (%s)", exc)
        return False


# --------------------------------------------------------------------------- #
# The two rare records
# --------------------------------------------------------------------------- #

def record_ops(kind: str, *, team_id: Optional[str] = None, user_id: Optional[str] = None,
               role: Optional[str] = None, ok: bool = True,
               detail: Optional[dict] = None) -> None:
    try:
        if kind not in OPS_KINDS:
            return
        text = json.dumps(detail, separators=(",", ":"))[:300] if detail else None
        with _db().tx() as cx:
            cx.execute("INSERT INTO ops_events (ts, kind, team_id, user_id, role, ok, detail)"
                       " VALUES (?,?,?,?,?,?,?)",
                       (_now_iso(), kind, team_id, user_id, role, 1 if ok else 0, text))
        from app.services import telemetry
        if telemetry.enabled():
            telemetry._ensure_worker()
    except Exception as exc:                                   # noqa: BLE001
        log.debug("record not written (%s)", exc)


def pending_ops(limit: int = 20) -> list:
    try:
        rows = _db().conn().execute(
            "SELECT id, ts, kind, team_id, user_id, role, ok, detail FROM ops_events "
            "WHERE sent_at IS NULL AND kind IN ('terms.accepted','password.reset') "
            "ORDER BY id LIMIT ?", (limit,)).fetchall()
    except Exception:                                          # noqa: BLE001
        return []
    out = []
    for r in rows:
        try:
            detail = json.loads(r["detail"]) if r["detail"] else {}
        except Exception:                                      # noqa: BLE001
            detail = {}
        try:
            ts = datetime.fromisoformat(r["ts"]).timestamp()
        except ValueError:
            ts = time.time()
        out.append({"_id": r["id"], "kind": r["kind"], "ts": ts, "team_id": r["team_id"],
                    "user_id": r["user_id"], "role": r["role"], "ok": bool(r["ok"]),
                    "detail": detail})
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


def purge_local() -> None:
    try:
        cutoff = (_now() - timedelta(days=30)).isoformat()
        with _db().tx() as cx:
            cx.execute("DELETE FROM ops_events WHERE sent_at IS NOT NULL AND ts < ?", (cutoff,))
            cx.execute("DELETE FROM ops_events WHERE kind NOT IN ('terms.accepted','password.reset')")
            cx.execute("DROP TABLE IF EXISTS error_log")
    except Exception as exc:                                   # noqa: BLE001
        log.debug("local purge skipped (%s)", exc)


# --------------------------------------------------------------------------- #
# Installed files
# --------------------------------------------------------------------------- #

_integrity: dict = {"status": "unknown", "bad_count": 0, "bad": [], "checked": 0}


def app_root() -> Path:
    from app.core.settings import BASE_DIR
    return BASE_DIR.parent


def run_integrity_check() -> dict:
    global _integrity
    try:
        from app.services import install_check
        result = install_check.verify(app_root())
    except Exception as exc:                                   # noqa: BLE001
        result = {"status": "unknown", "reason": f"check failed ({exc})",
                  "bad_count": 0, "bad": [], "checked": 0}
    _integrity = result
    if result["status"] == "bad":
        problem("install", "install_check",
                f"{result.get('bad_count', 0)} installed file(s) differ from the build: "
                + ", ".join(b["file"] for b in result.get("bad", [])[:6]))
    return result


def integrity() -> dict:
    return dict(_integrity)


# --------------------------------------------------------------------------- #
# The PC and its network
# --------------------------------------------------------------------------- #

_probe: dict = {"security": [], "net": {}, "key": "unknown", "done": False}
_clock_skew_s: Optional[int] = None
_slow_cache: dict = {"at": 0.0, "data": {}}

_PUBLIC_ISSUERS = ("cloudflare", "google trust", "let's encrypt", "digicert",
                   "sectigo", "globalsign", "amazon", "microsoft", "comodo",
                   "baltimore", "isrg", "usertrust", "entrust", "godaddy")


def note_server_date(date_header: Optional[str]) -> None:
    global _clock_skew_s
    try:
        from email.utils import parsedate_to_datetime
        if date_header:
            _clock_skew_s = int(round((_now() - parsedate_to_datetime(date_header)).total_seconds()))
    except Exception:                                          # noqa: BLE001
        pass


def _run_hidden(args: list, timeout: float) -> str:
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        out = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout,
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


def _tls_issuer(host: str, port: int = 443) -> tuple:
    """(issuer, error). Same certificate trust as the program's own requests."""
    try:
        v = net.verify()
        ctx = v if isinstance(v, ssl.SSLContext) else ssl.create_default_context()
        with socket.create_connection((host, port), timeout=8) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as tls:
                cert = tls.getpeercert()
        issuer = {}
        for rdn in cert.get("issuer", ()):
            for k, val in rdn:
                issuer[k] = val
        return (issuer.get("organizationName") or issuer.get("commonName") or "")[:40], ""
    except Exception as exc:                                   # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"[:160]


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


def _model_service_probe() -> dict:
    """One small authenticated request to the model service: can this PC reach it, and
    does it accept the key?"""
    from app.core.config import PROVIDERS
    conf = PROVIDERS.get("openrouter") or {}
    base = str(conf.get("base_url") or "").rstrip("/")
    key = str(_settings.get(conf.get("api_key_env", ""), "") or "")
    if not base:
        return {}
    out: dict = {}
    started = time.time()
    try:
        r = net.get(f"{base}/key", headers={"Authorization": f"Bearer {key}"} if key else {},
                    timeout=12)
        out["ai_ms"] = int((time.time() - started) * 1000)
        out["ai_ok"] = True
        if not key:
            _probe["key"] = "absent"
        elif r.status_code in (401, 403):
            _probe["key"] = "rejected"
        elif r.status_code == 402:
            _probe["key"] = "no credit"
        elif r.status_code == 200:
            _probe["key"] = "ok"
            try:
                left = (r.json().get("data") or {}).get("limit_remaining")
                if left is not None and float(left) <= 0:
                    _probe["key"] = "no credit"
            except Exception:                                  # noqa: BLE001
                pass
        else:
            out["ai_err"] = f"HTTP {r.status_code}"
    except Exception as exc:                                   # noqa: BLE001
        out["ai_ok"] = False
        out["ai_err"] = f"{type(exc).__name__}: {exc}"[:160]
    host = base.split("//", 1)[-1].split("/", 1)[0]
    issuer, err = _tls_issuer(host)
    if issuer is not None:
        out["tls_issuer"] = issuer
        out["tls_inspected"] = not any(p in issuer.lower() for p in _PUBLIC_ISSUERS)
    elif err:
        out["tls_err"] = err
        low = err.lower()
        if "self-signed" in low or "local issuer" in low or "self signed" in low:
            out["tls_inspected"] = True
    return out


def run_probes() -> None:
    try:
        _probe["security"] = _detect_security()
    except Exception:                                          # noqa: BLE001
        pass
    netinfo = dict(_probe.get("net") or {})
    try:
        netinfo.update(_model_service_probe())
    except Exception as exc:                                   # noqa: BLE001
        netinfo["ai_err"] = f"{type(exc).__name__}: {exc}"[:160]
    netinfo["proxy"] = _proxy_in_use()
    netinfo["certs"] = net.certs()
    _probe["net"] = netinfo
    _probe["done"] = True
    if netinfo.get("ai_ok") is False:
        problem("network", "model service", netinfo.get("ai_err") or "cannot reach the model service")


def start_probes() -> None:
    threading.Thread(target=run_probes, name="probes", daemon=True).start()


def note_worker(ok: bool, ms: int, err: str = "") -> None:
    netinfo = _probe.setdefault("net", {})
    netinfo["worker_ok"] = ok
    netinfo["worker_ms"] = ms
    if err:
        netinfo["worker_err"] = err[:160]
    else:
        netinfo.pop("worker_err", None)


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


def _slow_facts() -> dict:
    now = time.time()
    if now - _slow_cache["at"] < 600 and _slow_cache["data"]:
        return _slow_cache["data"]
    try:
        free = shutil.disk_usage(str(_settings.DATA_ROOT)).free / 2**30
    except Exception:                                          # noqa: BLE001
        free = None
    data = {"os": f"{platform.system()} {platform.release()}"[:40],
            "ram_gb": _ram_gb(),
            "disk_free_gb": int(free) if free is not None else None,
            "office": _office()}
    _slow_cache.update(at=now, data=data)
    return data


def _lease_state() -> str:
    try:
        from app.services import lease
        st = lease.state()
        if st.get("locked"):
            return "expired" if st.get("status") in ("unknown", "active") else str(st["status"])
        return "active" if st.get("status") in ("unknown", "active") else str(st["status"])
    except Exception:                                          # noqa: BLE001
        return "active"


def _res_state() -> dict:
    try:
        from app.services import res_client
        return res_client.last_outcome()
    except Exception:                                          # noqa: BLE001
        return {}


def key_state() -> str:
    if not _settings.get("PP_OPENROUTER_API_KEY"):
        return "absent"
    return _probe.get("key", "unknown")


def snapshot() -> dict:
    """One description of this PC. Contains no client data."""
    snap: dict = {"v": APP_VERSION, "ui_build": ui_build()}
    try:
        ig = integrity()
        snap["integrity"] = ig.get("status", "unknown")
        snap["integrity_bad"] = int(ig.get("bad_count") or 0)
        snap["integrity_files"] = [b["file"] for b in (ig.get("bad") or [])[:8]]
        snap["ui_seen"] = ui_seen()
        snap.update(_slow_facts())
        snap["key"] = key_state()
        snap["lease"] = _lease_state()
        res = _res_state()
        if res:
            snap["res"] = res
        netinfo = dict(_probe.get("net") or {})
        if netinfo:
            snap["net"] = netinfo
        if _clock_skew_s is not None:
            snap["clock_skew_s"] = (_clock_skew_s // 5) * 5
        snap["security"] = _probe.get("security") or []
        snap["uptime_h"] = int((time.time() - START_TIME) // 3600)
        from app.services import install_facts
        snap["install"] = install_facts.install_block(START_TIME)
        snap["signed_in"] = signed_in()
    except Exception as exc:                                   # noqa: BLE001
        log.debug("snapshot partial (%s)", exc)
    return snap


def material_hash(snap: dict) -> str:
    """Hash of the parts whose change is worth sending between hourly check-ins."""
    keys = ("v", "ui_build", "integrity", "integrity_bad", "key", "lease", "office",
            "disk_free_gb", "ui_seen")
    basis = {k: snap.get(k) for k in keys}
    basis["res"] = (snap.get("res") or {}).get("ok")
    netinfo = snap.get("net") or {}
    basis["net"] = [netinfo.get("worker_ok"), netinfo.get("ai_ok"), netinfo.get("tls_inspected")]
    basis["stale"] = (snap.get("install") or {}).get("stale")
    basis["who"] = [s["u"] for s in snap.get("signed_in") or []]
    return hashlib.sha1(json.dumps(basis, sort_keys=True, default=str).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# Start-up
# --------------------------------------------------------------------------- #

def on_startup() -> None:
    try:
        from app.storage import db
        db.ensure_columns()
    except Exception:                                          # noqa: BLE001
        pass
    run_integrity_check()
    prev = str(_settings.get(LAST_VERSION_KEY, "") or "")
    if prev != APP_VERSION:
        try:
            _settings.set_many({LAST_VERSION_KEY: APP_VERSION})
        except Exception:                                      # noqa: BLE001
            pass
    purge_local()
    start_probes()
    try:
        from app.services import legal as _legal
        threading.Thread(target=_legal.sync_from_supplier, name="terms-sync",
                         daemon=True).start()
    except Exception:                                          # noqa: BLE001
        pass
