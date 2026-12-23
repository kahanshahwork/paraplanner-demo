"""
Reports to the supplier: what each model job did, what went wrong, and how this PC is.

WHAT MAY LEAVE THIS MACHINE
An allowlist. Every field sent is named in EVENT_FIELDS and META_FIELDS below; anything
else a caller passes is dropped before it is stored. Never sent: client names, case
names, file names, document or CCM text, prompts or replies. Error text is sent whole
(so the supplier sees what the person saw) after paths, file names, e-mail addresses and
secrets have been blanked (scrub.py). People and teams are opaque ids.

NOTHING WAITS ON THE NETWORK
Each event is written to the local ledger first (usage_events, sent_at NULL means unsent).
A background thread sends what is unsent and marks it sent only after the supplier
accepted it. Offline for a week means the week arrives when the PC is back; closing the
program loses nothing.
"""
from __future__ import annotations

import atexit
import json as _json
import logging
import platform
import threading
import time
from typing import Any, Optional

from app.core import settings as _settings
from app.services import net
from app.services import run_record
from app.services import scrub as _scrub
from app.version import APP_VERSION  # noqa: F401  (re-exported)

log = logging.getLogger("paraplanner.telemetry")

RATES_KEY = "PP_RATES"
CONFIG_VERSION_KEY = "PP_CONFIG_VERSION"

EVENT_FIELDS = {
    "event", "team_id", "user_id", "role", "model",
    "tokens_in", "tokens_out", "reasoning_tokens", "cached_tokens",
    "ms", "ok", "error", "res_version", "meta",
}

META_FIELDS = {
    "front", "cat", "http", "where", "ui",
    "provider", "generation_id", "finish", "ttft_ms",
    "docs", "params", "passes", "cutoff", "prepare_ms", "tools_ms",
    "effort", "max_out", "pin", "dropped", "refit", "retries",
    "pin_dropped", "pin_ignored", "key_renewed", "pin_miss", "thin",
}
META_MAX_CHARS = 1400
META_TEXT_MAX = 80

REPORTED_EVENTS = {
    "chat.message", "soa.chat", "roa.chat", "compliance.chat", "compliance.review",
    "review.run", "extraction.run", "compliance.comprehension",
    "prepare.run", "app.problem", "telemetry.test", "strategy.run", "fixes.run",
}

BATCH_SIZE = 50
FLUSH_SECONDS = 30
ERROR_MAX_CHARS = _scrub.ERROR_MAX
HEALTH_MIN_GAP_S = 600

_thread: Optional[threading.Thread] = None
_stop = threading.Event()
_lock = threading.Lock()

_last_hello: dict = {"attempted": False}
_last_send: dict = {"attempted": False}
_last_health: dict = {"hash": None, "at": 0.0}
_sent_ok = 0
_sent_failed = 0

_install_status: dict = {"status": "active", "reason": None, "checked_at": None}


def clean_meta(meta) -> Optional[str]:
    if not isinstance(meta, dict):
        return None
    out = {}
    for k, v in meta.items():
        if k not in META_FIELDS:
            continue
        if isinstance(v, bool) or v is None:
            out[k] = v
        elif isinstance(v, (int, float)):
            out[k] = round(v, 3) if isinstance(v, float) else v
        elif isinstance(v, str):
            out[k] = v[:META_TEXT_MAX]
    text = _json.dumps(out, separators=(",", ":"))
    return text[:META_MAX_CHARS] if out else None


# --------------------------------------------------------------------------- #
# Identity of this install
# --------------------------------------------------------------------------- #

def install_id() -> str:
    existing = _settings.get("PP_INSTALL_ID")
    if existing:
        return str(existing)
    import secrets
    new = "ins_" + secrets.token_hex(8)
    _settings.set_many({"PP_INSTALL_ID": new})
    return new


def _urls() -> tuple:
    return (str(_settings.get("PP_CONTROL_URL", "")).rstrip("/"),
            str(_settings.get("PP_LICENCE_KEY", "")))


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "User-Agent": "paraplanner-app/1.0"}


def control_post(path: str, body: Optional[dict] = None, timeout: float = 15):
    """POST to the supplier as this install. Returns (status, json-or-{}).
    Raises when not configured or the network fails."""
    url, key = _urls()
    if not url or not key:
        raise RuntimeError("this installation is not connected to ParaIQ support")
    r = net.post(f"{url}{path}", json={"install_id": install_id(), **(body or {})},
                 headers=_headers(key), timeout=timeout)
    try:
        data = r.json()
    except Exception:                                          # noqa: BLE001
        data = {}
    return r.status_code, data


def enabled() -> bool:
    return bool(_settings.get("PP_CONTROL_URL")) and bool(_settings.get("PP_LICENCE_KEY"))


# --------------------------------------------------------------------------- #
# Recording
# --------------------------------------------------------------------------- #

def record(event: str, **fields: Any) -> None:
    """Store one event locally and wake the sender. Never raises, never waits."""
    try:
        _record_local(event, run_record.enrich(event, fields))
    except Exception as exc:                                   # noqa: BLE001
        log.debug("event not recorded (%s)", exc)
    try:
        if enabled():
            _ensure_worker()
    except Exception:                                          # noqa: BLE001
        pass


def _owner_aware_team(row: dict):
    """An owner's work is credited to the owner's own team, or to nobody."""
    team = row.get("team_id")
    if str(row.get("role") or "") != "owner":
        return team
    if not team:
        return None
    try:
        from app.storage import db as _db
        found = _db.conn().execute(
            "SELECT team_id FROM users WHERE user_id = ?",
            (row.get("user_id"),)).fetchone()
        if found and found["team_id"] and found["team_id"] == team:
            return team
    except Exception:                                          # noqa: BLE001
        pass
    return None


def _record_local(event: str, fields: dict) -> None:
    from datetime import datetime, timezone
    from app.storage import db

    now = datetime.now(timezone.utc)
    row = {k: v for k, v in fields.items() if k in EVENT_FIELDS}
    row["team_id"] = _owner_aware_team(row)
    err = row.get("error")
    with db.tx() as cx:
        cx.execute(
            """INSERT INTO usage_events
               (ts, day, event, team_id, user_id, role, model, tokens_in,
                tokens_out, reasoning_tokens, cached_tokens, ms, ok, error,
                res_version, meta)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (now.isoformat(), now.strftime("%Y-%m-%d"), event,
             row.get("team_id"), row.get("user_id"), row.get("role"),
             row.get("model"), int(row.get("tokens_in") or 0),
             int(row.get("tokens_out") or 0),
             int(row.get("reasoning_tokens") or 0),
             int(row.get("cached_tokens") or 0), int(row.get("ms") or 0),
             1 if row.get("ok", True) else 0,
             _scrub.scrub(err, ERROR_MAX_CHARS) if err else None,
             row.get("res_version"), clean_meta(row.get("meta"))))


# --------------------------------------------------------------------------- #
# The background sender
# --------------------------------------------------------------------------- #

def _ensure_worker() -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, name="telemetry", daemon=True)
            _thread.start()


def _loop() -> None:
    while not _stop.is_set():
        try:
            sent = _drain_once()
        except Exception as exc:                               # noqa: BLE001
            log.debug("send failed (%s)", exc)
            sent = 0
        _stop.wait(0.5 if sent >= BATCH_SIZE else FLUSH_SECONDS)


def _epoch(ts: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(ts).timestamp()
    except Exception:                                          # noqa: BLE001
        return time.time()


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


_drain_lock = threading.Lock()


def _drain_once() -> int:
    """Send one batch of unsent events, the pending records and (when it changed)
    the PC's snapshot, in ONE request. Marks them only after the supplier accepted.

    ONE DRAIN AT A TIME (0.7.22). The background sender and flush() -- which runs at
    exit -- could both read the same unsent rows and post them twice, and the
    supplier's dashboard then counted that usage twice. Found because a test that
    expects exactly 120 deliveries occasionally saw 121."""
    with _drain_lock:
        return _drain_locked()


def _drain_locked() -> int:
    if not enabled():
        return 0
    from app.storage import db
    from app.services import fleet

    rows = db.conn().execute(
        f"""SELECT id, ts, event, team_id, user_id, role, model, tokens_in,
                   tokens_out, reasoning_tokens, cached_tokens, ms, ok, error,
                   res_version, meta
              FROM usage_events WHERE sent_at IS NULL
             ORDER BY id LIMIT {BATCH_SIZE}""").fetchall()
    ops = fleet.pending_ops()

    extra: dict = {}
    health_hash = None
    try:
        snap = fleet.snapshot()
        health_hash = fleet.material_hash(snap)
        if (health_hash != _last_health["hash"]
                and time.time() - _last_health["at"] >= HEALTH_MIN_GAP_S):
            extra["health"] = snap
    except Exception:                                          # noqa: BLE001
        pass

    if not rows and not ops and "health" not in extra:
        return 0

    batch, ids = [], []
    for r in rows:
        ids.append(r["id"])
        event = {"event": r["event"], "ts": _epoch(r["ts"])}
        for field in EVENT_FIELDS:
            if field in r.keys():
                value = r[field]
                if field == "ok":
                    value = bool(value)
                elif field == "meta":
                    try:
                        value = _json.loads(value) if value else None
                    except Exception:                          # noqa: BLE001
                        value = None
                event[field] = value
        batch.append(event)
    if ops:
        extra["ops"] = [{k: v for k, v in o.items() if k != "_id"} for o in ops]

    if not _send(batch, extra):
        return 0

    if "health" in extra:
        _last_health.update(hash=health_hash, at=time.time())
    if ids:
        with db.tx() as cx:
            cx.execute(f"UPDATE usage_events SET sent_at = ? WHERE id IN "
                       f"({','.join('?' * len(ids))})", [_now_iso(), *ids])
    fleet.mark_ops_sent([o["_id"] for o in ops])
    return len(ids) + len(ops)


def unsent_count() -> int:
    try:
        from app.storage import db
        row = db.conn().execute(
            "SELECT COUNT(*) AS n FROM usage_events WHERE sent_at IS NULL").fetchone()
        return int(row["n"]) if row else 0
    except Exception:                                          # noqa: BLE001
        return 0


def _explain_status(status: int, worker_error: str, raw: str) -> str:
    if status in (401, 403):
        if worker_error:
            return (f"the supplier rejected this licence key ({worker_error}). "
                    f"Check the key is issued and still active.")
        body = (raw or "")[:160].replace("\n", " ")
        extra = (" This is Cloudflare's automated-client check (error 1010), not "
                 "the licence." if "1010" in body else "")
        return f"blocked before reaching the supplier ({status}).{extra} [{body}]"
    if status == 503:
        return (f"the supplier's service is reachable but its database is not bound "
                f"({worker_error or 'not configured'}).")
    if status == 404:
        return "the supplier address is wrong: the endpoint is not there."
    return f"the supplier returned {status}. {worker_error}".strip()


def _note_failure(status: Optional[int], text: str) -> None:
    try:
        from app.services import fleet
        fleet.note_worker(False, 0, text)
        fleet.problem("licence" if status in (401, 403) else "network",
                      "supplier connection", text, http=status)
    except Exception:                                          # noqa: BLE001
        pass


def _send(batch: list, extra: Optional[dict] = None) -> bool:
    """Post one request. True only if the rows may be marked sent.

    200 accepted. 401/403/429/5xx/network: keep and retry. Any other 4xx: the Worker
    will never accept this, so discard (one bad batch must not block the rest)."""
    global _sent_ok, _sent_failed
    url, key = _urls()
    if not url or not key:
        _last_send.update(attempted=True, at=time.time(), ok=False, count=len(batch),
                          detail="not configured: no supplier address or no licence key")
        return False
    started = time.time()
    try:
        r = net.post(f"{url}/v1/events",
                     json={"install_id": install_id(), "app_version": APP_VERSION,
                           "events": batch, **(extra or {})},
                     headers=_headers(key), timeout=15)
        ms = int((time.time() - started) * 1000)
        stored = None
        detail = ""
        payload = None
        try:
            payload = r.json()
            stored = payload.get("stored")
            if isinstance(payload.get("error"), str):
                detail = payload["error"]
        except Exception:                                      # noqa: BLE001
            payload = None
        if r.status_code == 200:
            _sent_ok += 1
            _last_send.update(attempted=True, at=time.time(), ok=True, count=len(batch),
                              stored=stored, status=200,
                              detail=f"accepted {stored} of {len(batch)}")
            _apply_reply(r)
            try:
                from app.services import fleet
                fleet.note_worker(True, ms)
            except Exception:                                  # noqa: BLE001
                pass
            _note_config_version(r)
            return True
        _sent_failed += 1
        hint = _explain_status(r.status_code, detail, r.text if payload is None else "")
        _last_send.update(attempted=True, at=time.time(), ok=False, count=len(batch),
                          status=r.status_code, detail=hint)
        log.warning("report rejected: %s", hint)
        _note_failure(r.status_code, hint)
        if 400 <= r.status_code < 500 and r.status_code not in (401, 403, 429):
            return True
        return False
    except Exception as exc:                                   # noqa: BLE001
        _sent_failed += 1
        text = f"could not reach the supplier ({type(exc).__name__}: {exc})"
        _last_send.update(attempted=True, at=time.time(), ok=False, count=len(batch),
                          detail=text)
        log.debug("report not delivered (%s)", exc)
        _note_failure(None, text)
        return False


def _apply_reply(r) -> None:
    try:
        from app.services import fleet, legal
        fleet.note_server_date(r.headers.get("date"))
        cmds = (r.json() or {}).get("commands")
        if isinstance(cmds, dict):
            legal.note_remote_version(cmds.get("terms_version"))
    except Exception:                                          # noqa: BLE001
        pass


def _note_config_version(r) -> None:
    """Refresh models, pins and prices when the supplier says they changed."""
    try:
        version = str((r.json() or {}).get("config_version") or "")
    except Exception:                                          # noqa: BLE001
        return
    if not version or version == str(_settings.get(CONFIG_VERSION_KEY, "") or ""):
        return
    log.info("settings changed at the supplier; refreshing")
    try:
        hello()
    except Exception as exc:                                   # noqa: BLE001
        log.info("settings refresh failed, keeping current settings: %s", exc)


# --------------------------------------------------------------------------- #
# Roster, heartbeat
# --------------------------------------------------------------------------- #

def send_roster() -> dict:
    """Names of staff and teams behind the ids the supplier already stores.
    Never client names."""
    if not enabled():
        return {"ok": False, "reason": "not configured"}
    url, key = _urls()
    try:
        from app.services import auth as _auth
        from app.storage import db as _db

        teams = [{"team_id": t["team_id"], "name": t.get("name") or ""}
                 for t in _auth.list_teams()]
        rows = _db.conn().execute(
            "SELECT user_id, display_name, username, role, team_id, status "
            "FROM users").fetchall()
        members = [{"user_id": r["user_id"],
                    "name": r["display_name"] or r["username"] or "",
                    "role": r["role"], "team_id": r["team_id"],
                    "status": r["status"]} for r in rows]
        r = net.post(f"{url}/v1/roster",
                     json={"install_id": install_id(),
                           "firm": str(_settings.get("PP_FIRM_NAME", "") or ""),
                           "teams": teams, "members": members},
                     headers=_headers(key), timeout=20)
        return {"ok": r.status_code == 200, "status": r.status_code,
                "teams": len(teams), "members": len(members)}
    except Exception as exc:                                   # noqa: BLE001
        log.debug("roster not sent (%s)", exc)
        return {"ok": False, "error": str(exc)}


def _machine_facts() -> dict:
    try:
        from app.services.fingerprint import machine_facts
        return machine_facts()
    except Exception:                                          # noqa: BLE001
        return {}


def install_status() -> dict:
    return dict(_install_status)


def hello() -> dict:
    """Announce this install, send its snapshot, and take what the supplier hands down
    (addresses, models, provider pins, model key, prices)."""
    if not enabled():
        _last_hello.update(attempted=True, at=time.time(), ok=False,
                           detail="not configured")
        return {"ok": False, "reason": "not configured"}
    url, key = _urls()
    started = time.time()
    try:
        from app.services import fleet
        snap = fleet.snapshot()
    except Exception:                                          # noqa: BLE001
        snap = {}
    try:
        r = net.post(f"{url}/v1/hello",
                     json={"install_id": install_id(),
                           "firm": str(_settings.get("PP_FIRM_NAME", "") or ""),
                           "app_version": APP_VERSION,
                           **_machine_facts(),
                           "os": f"{platform.system()} {platform.release()}",
                           **({"health": snap} if snap else {})},
                     headers=_headers(key), timeout=15)
        ms = int((time.time() - started) * 1000)
        if r.status_code == 200:
            body = r.json()
            _apply_reply(r)
            try:
                from app.services import fleet
                fleet.note_worker(True, ms)
            except Exception:                                  # noqa: BLE001
                pass
            if snap:
                try:
                    _last_health.update(hash=fleet.material_hash(snap), at=time.time())
                except Exception:                              # noqa: BLE001
                    pass
            from app import channel as _channel
            wrong = _channel.reply_mismatch(body)
            if wrong:
                _last_hello.update(attempted=True, at=time.time(), ok=False,
                                   status=200, detail=wrong)
                log.warning("heartbeat ignored: %s", wrong)
                return {"ok": False, "status": 200, "detail": wrong}
            _last_hello.update(attempted=True, at=time.time(), ok=True, status=200,
                               firm=body.get("firm"),
                               install_status=body.get("install_status"),
                               detail="registered")
            if body.get("install_status"):
                _install_status.update(status=body["install_status"],
                                       reason=body.get("install_reason"),
                                       checked_at=time.time())
            try:
                if body.get("control_url") or body.get("res_url"):
                    from app.services import activation
                    activation.apply_addresses(body.get("control_url"),
                                               body.get("res_url"))
                if body.get("models"):
                    from app.services import task_models
                    task_models.apply(body["models"])
                if body.get("model_providers") is not None:
                    from app.services import task_models
                    task_models.apply_providers(body["model_providers"])
                if body.get("host_limits") is not None:
                    from app.services import task_models
                    task_models.apply_host_limits(body["host_limits"])
                if body.get("model_key"):
                    from app.services import activation
                    activation.apply_model_key(body["model_key"])
                if body.get("config_version"):
                    _settings.set_many(
                        {CONFIG_VERSION_KEY: str(body["config_version"])})
                if isinstance(body.get("rates"), dict):
                    _settings.set_many({RATES_KEY: _json.dumps(body["rates"])})
            except Exception:                                  # noqa: BLE001
                pass
            return body
        detail = ""
        try:
            detail = str(r.json().get("error") or "")
        except Exception:                                      # noqa: BLE001
            detail = ""
        hint = _explain_status(r.status_code, detail, r.text)
        _last_hello.update(attempted=True, at=time.time(), ok=False,
                           status=r.status_code, detail=hint)
        log.warning("heartbeat failed: %s", hint)
        _note_failure(r.status_code, hint)
        return {"ok": False, "status": r.status_code, "detail": hint}
    except Exception as exc:                                   # noqa: BLE001
        detail = f"could not reach the supplier ({type(exc).__name__}: {exc})"
        _last_hello.update(attempted=True, at=time.time(), ok=False, detail=detail)
        _note_failure(None, detail)
        return {"ok": False, "error": str(exc), "detail": detail}


_roster_timer: Optional[threading.Timer] = None
_roster_lock = threading.Lock()
ROSTER_DEBOUNCE_SECONDS = 3.0


def push_roster_soon(delay: float = ROSTER_DEBOUNCE_SECONDS) -> None:
    """Send the roster shortly; a burst of changes becomes one send."""
    global _roster_timer
    try:
        if not enabled():
            return
        with _roster_lock:
            if _roster_timer is not None:
                _roster_timer.cancel()
            _roster_timer = threading.Timer(delay, _push_roster_now)
            _roster_timer.daemon = True
            _roster_timer.start()
    except Exception:                                          # noqa: BLE001
        pass


def _push_roster_now() -> None:
    try:
        send_roster()
    except Exception as exc:                                   # noqa: BLE001
        log.debug("roster push failed (%s)", exc)


def start() -> None:
    """Begin reporting. Safe to call again whenever settings change."""
    if not enabled():
        log.info("reporting off: no supplier address or no licence key")
        return

    def _greet():
        hello()
        send_roster()
        while True:
            time.sleep(3600)
            try:
                hello()
            except Exception as exc:                           # noqa: BLE001
                log.info("settings refresh failed, keeping current settings: %s", exc)

    threading.Thread(target=_greet, name="telemetry-hello", daemon=True).start()
    _ensure_worker()


# --------------------------------------------------------------------------- #
# What the settings page shows
# --------------------------------------------------------------------------- #

def diagnose() -> dict:
    url, key = _urls()
    checks = [
        {"name": "Supplier address set", "ok": bool(url),
         "detail": url or "No supplier address is set, so reporting is off."},
        {"name": "Licence key set", "ok": bool(key),
         "detail": "set" if key else "No licence key is set, so reporting is off."},
    ]
    if _last_hello.get("attempted"):
        checks.append({"name": "Registered with the supplier",
                       "ok": bool(_last_hello.get("ok")),
                       "detail": _last_hello.get("detail") or ""})
    else:
        checks.append({"name": "Registered with the supplier", "ok": False,
                       "detail": "no check-in has been attempted yet"})
    if _last_send.get("attempted"):
        checks.append({"name": "Last report delivered",
                       "ok": bool(_last_send.get("ok")),
                       "detail": _last_send.get("detail") or ""})
    else:
        checks.append({"name": "Last report delivered", "ok": None,
                       "detail": f"nothing sent yet; reports go out about every "
                                 f"{FLUSH_SECONDS} seconds"})
    return {
        "enabled": enabled(),
        "install_id": install_id() if enabled() else None,
        "app_version": APP_VERSION,
        "checks": checks,
        "queued_now": unsent_count(),
        "batches_accepted": _sent_ok,
        "batches_rejected": _sent_failed,
        "last_heartbeat": dict(_last_hello),
        "last_batch": dict(_last_send),
        "reporting_events": sorted(REPORTED_EVENTS),
        "fields_sent": sorted(EVENT_FIELDS),
        "also_sent": ["this firm's name", "team names", "staff names and roles",
                      "this computer's name and an anonymous machine id",
                      "which people are signed in (an anonymous id matched to the staff list)",
                      "the exact message shown when a job or the program fails, with file "
                      "names, paths, e-mail addresses and keys removed",
                      "a snapshot of this PC: version, whether the installed files are "
                      "intact, free disk space, whether Word/Excel/PowerPoint are present, "
                      "whether the model service and supplier can be reached, the security "
                      "software's name",
                      "that a person accepted the terms of use, and which version",
                      "that an owner asked to reset a password (never a password)"],
        "never_sent": ["client names", "case names", "file names", "document text",
                       "CCM contents", "message text", "prompts", "completions"],
    }


def test_connection() -> dict:
    """Check the whole chain now, synchronously, and say where it stops."""
    if not enabled():
        return {"ok": False, "stage": "configuration",
                "detail": "reporting is off: " + (
                    "no supplier address is set" if not _settings.get("PP_CONTROL_URL")
                    else "no licence key is set"),
                "diagnosis": diagnose()}
    started = time.time()
    h = hello()
    if not h.get("ok"):
        return {"ok": False, "stage": "heartbeat",
                "detail": h.get("detail") or h.get("error") or "the check-in failed",
                "diagnosis": diagnose()}
    _send([{"event": "telemetry.test", "ts": time.time(), "ok": True,
            "ms": int((time.time() - started) * 1000)}])
    if not _last_send.get("ok"):
        return {"ok": False, "stage": "events",
                "detail": _last_send.get("detail") or "the test report was not stored",
                "diagnosis": diagnose()}
    return {"ok": True, "stage": "complete",
            "detail": f"registered as {install_id()} and a test report was stored.",
            "firm": h.get("firm"),
            "latest_version": h.get("latest_version"),
            "diagnosis": diagnose()}


def flush(seconds: float = 3.0) -> int:
    """Send what is waiting, bounded so it cannot hang exit."""
    deadline = time.time() + max(0.0, seconds)
    sent = 0
    while time.time() < deadline:
        try:
            n = _drain_once()
        except Exception:                                      # noqa: BLE001
            break
        if not n:
            break
        sent += n
    return sent


atexit.register(lambda: flush(3.0))
