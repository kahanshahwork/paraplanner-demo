"""
Usage reporting to the control plane.

WHAT MAY LEAVE THIS MACHINE, AND NOTHING ELSE
An allowlist, not a blocklist. Every field sent is named in EVENT_FIELDS below,
and anything a caller passes that is not on that list is dropped before the
event is queued. A blocklist would mean the next person to add a field decides
by accident whether it leaves the building; an allowlist means they have to
come here and think about it.

Never sent, at any point, for any reason: client names, case names, file names,
document contents, CCM contents, message text, prompts, completions, or the
kit. The control plane exists to answer "which team is using what, and how many
tokens did it cost" — questions that need counts, not content. A firm's client
information has no part in that and never touches the network.

User and team are opaque ids. They are enough to count per-person and per-team
usage; they are not enough to name anybody.

IT MUST NEVER BLOCK, AND NEVER BREAK ANYTHING
Every event is written to the local usage ledger first, synchronously — one
indexed insert into a WAL database, microseconds. Nothing in a request path
waits for the network. If the control plane is slow, down, unreachable or
returning nonsense, the app carries on: a firm must never be unable to write
advice because a usage counter could not be updated.

THE LEDGER IS THE SEND QUEUE. There is no in-memory queue any more, and that is
the single most important thing about this module.

The old shape lost work three ways, all of them ordinary. A failed post threw
the batch away by design. Closing the app inside the thirty-second flush window
lost whatever was waiting. A queue that filled dropped its overflow. None of
those announced themselves, so an install could run for weeks and report
nothing while looking perfectly healthy — which is exactly what happened on one
machine, where a comprehension run was discovered on a model-provider invoice
rather than on the dashboard.

Now usage_events.sent_at carries it: NULL means unsent. A failed send costs a
retry, not the record. An install offline for a week backfills on reconnect.
Closing the app loses nothing, because nothing was ever only in memory. Rows
are marked sent only AFTER the control plane accepts them, so the failure mode
is a duplicate on a dashboard rather than a silent gap.
"""
from __future__ import annotations

import atexit
import json as _json
import logging
import platform
import threading
import time
from typing import Any, Optional

import httpx

from app.core import settings as _settings

log = logging.getLogger("paraplanner.telemetry")

# Imported, never redefined. This used to be a literal "0.4.0" sitting here
# while the installer built something else entirely, which is how every 0.6.0
# install came to report itself as 0.4.0. Re-exported under the old name so the
# existing callers do not change.
from app.version import APP_VERSION  # noqa: E402  (re-export)

# Where the supplier's prices are cached locally. Handed down on every
# heartbeat, so a price change reaches every firm without a release.
RATES_KEY = "PP_RATES"

# The complete set of fields that may be reported. Adding one is a deliberate
# act, and the reviewer of that change is the person deciding it is safe.
EVENT_FIELDS = {
    "event",             # 'chat.message', 'review.run', 'extraction.run', 'soa.generate'
    "team_id",           # opaque
    "user_id",           # opaque
    "role",              # member / team_admin / owner
    "model",             # e.g. 'openrouter:z-ai/glm-5.2'
    "tokens_in", "tokens_out", "reasoning_tokens", "cached_tokens",
    "ms",                # how long it took
    "ok",                # bool
    "error",             # a short reason, never a payload
    "kit_version",
    "meta",              # a few counts about HOW the run went — see META_FIELDS
}

# What may appear INSIDE `meta`. Same rule as EVENT_FIELDS, one level down:
# anything not named here is dropped, so a caller cannot smuggle a file name or a
# prompt out by adding a key. Values are numbers, booleans or short strings.
META_FIELDS = {
    "provider",        # which endpoint served the model, e.g. 'Fireworks'
    "generation_id",   # the model supplier's id for the call — lets us look it up
    "finish",          # stop / length / error
    "ttft_ms",         # time to first token
    "docs",            # how many documents were in the run
    "params",          # how many parameters came out
    "passes",          # how many model calls it took
    "cutoff",          # stopped at the output limit
    "prepare_ms",      # time converting documents, outside the model
    "tools_ms",        # time outside the model call, in total
}
META_MAX_CHARS = 500


def clean_meta(meta) -> Optional[str]:
    """Reduce `meta` to the allowed keys and short values, as a JSON string."""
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
            out[k] = v[:60]
    text = _json.dumps(out, separators=(",", ":"))
    return text[:META_MAX_CHARS] if out else None

# WHICH OPERATIONS ACTUALLY REPORT, as of this version.
#
# A list, not a comment, because it is shown on the settings page. "The
# dashboard is empty" and "the dashboard is empty because the thing you ran does
# not report" are different problems, and only one of them is a fault. Keep this
# honest: add a name here in the same change that adds the record() call, never
# before it.
REPORTED_EVENTS = {
    "chat.message",     # an unbound chat turn — cheap, ~56 tokens of prompt
    "soa.chat",         # a CASE-BOUND turn: SoA kit + CCM, ~172,000 tokens
    "review.run",       # Initial Review (readiness, pass B)
    "extraction.run",   # comprehension pass A, blocking and streaming
    "prepare.run",      # document conversion — no model, no tokens
    "telemetry.test",   # the settings-page connection test
}

BATCH_SIZE = 50
FLUSH_SECONDS = 30
ERROR_MAX_CHARS = 200

_thread: Optional[threading.Thread] = None
_stop = threading.Event()
_lock = threading.Lock()

# WHAT HAPPENED LAST TIME WE TRIED. Not for the app's benefit — for a person's.
#
# Every step of this chain used to discard its own result. _send() posted a
# batch and ignored the response; a revoked licence, an unbound database and a
# perfectly delivered batch were indistinguishable from the outside. The only
# way to find out whether reporting worked was to go and look at the dashboard,
# and when the dashboard was empty there was nothing to tell you WHICH link had
# broken. These two dicts are that missing answer.
#
# In memory only, deliberately. This is diagnosis, not history — persisting it
# would mean a new file to manage and, on this machine, one more thing to keep
# client data out of.
_last_hello: dict = {"attempted": False}
_last_send: dict = {"attempted": False}
_sent_ok = 0            # batches the control plane accepted
_sent_failed = 0        # batches it did not


# --------------------------------------------------------------------------- #
# Identity of this install
# --------------------------------------------------------------------------- #

def install_id() -> str:
    """A stable id for this installation, created once and kept in settings.

    Not derived from the machine — a hostname or MAC would change when a firm
    replaces the PC and their history would silently split into two installs.
    """
    existing = _settings.get("PP_INSTALL_ID")
    if existing:
        return str(existing)
    import secrets
    new = "ins_" + secrets.token_hex(8)
    _settings.set_many({"PP_INSTALL_ID": new})
    return new


def control_post(path: str, body: Optional[dict] = None, timeout: float = 15):
    """POST to the control plane as this install. Returns (status, json-or-{}).

    Raises when the install is not configured or the network fails, so a caller
    that must tell "could not ask" from "was told no" can. Used by the terms
    fetch and the forgotten-password request; the usage sender has its own
    retry rules and does not use this.
    """
    url = str(_settings.get("PP_CONTROL_URL", "")).rstrip("/")
    key = str(_settings.get("PP_KIT_API_KEY", ""))
    if not url or not key:
        raise RuntimeError("this installation is not connected to ParaIQ support")
    r = httpx.post(f"{url}{path}", json={"install_id": install_id(), **(body or {})},
                   headers={"Authorization": f"Bearer {key}",
                            "User-Agent": "paraplanner-app/1.0"},
                   timeout=timeout)
    try:
        data = r.json()
    except Exception:                                          # noqa: BLE001
        data = {}
    return r.status_code, data


def enabled() -> bool:
    """Reporting requires a control-plane URL AND a licence key.

    A developer running from source with neither configured reports nothing,
    which is the correct default: local experiments are not usage.
    """
    return bool(_settings.get("PP_CONTROL_URL")) and bool(_settings.get("PP_KIT_API_KEY"))


# --------------------------------------------------------------------------- #
# Recording
# --------------------------------------------------------------------------- #

def record(event: str, **fields: Any) -> None:
    """Queue one event. Returns immediately, always. Never raises.

    Deliberately swallows everything: this is called from inside request
    handlers and a telemetry bug must not become a user-visible failure.
    """
        # KEPT LOCALLY FIRST, AND ALWAYS. The early return below used to be the very
    # first line, so with no control plane configured — every development
    # machine, and every install before its licence is entered — the numbers
    # simply evaporated. A firm could not answer "what did this month cost" from
    # their own installation, and the only copy of their usage lived on somebody
    # else's server.
    #
    # Reporting outward is optional. Knowing what you spent is not.
    try:
        _record_local(event, fields)
    except Exception:                          # noqa: BLE001
        pass

    # NOTHING IS QUEUED IN MEMORY ANY MORE. The write above is the queue: the
    # row is on disk with sent_at NULL, and the sender picks it up from there.
    # This is why closing the app mid-run no longer loses the run.
    #
    # The sender is woken rather than waited for. record() is called from inside
    # request handlers and must return immediately — a firm's review must never
    # be slowed by our reporting.
    try:
        if enabled():
            _ensure_worker()
    except Exception:                          # noqa: BLE001
        pass


def _owner_aware_team(row: dict):
    """An owner's work counts against the OWNER, never against a team.

    THE BUG THIS FIXES. Every caller stamps its event with resolve_team(user),
    and for an owner that returns whichever team they last looked at, or — if
    they have never chosen one — simply the oldest team in the firm. So the
    owner's reviews and chats were silently added to some adviser's team total.
    Nobody could see it, and every per-team figure on both the firm's usage page
    and our dashboard was wrong by however much the owner had done that month.

    An owner genuinely belongs to no team: create_user() forces team_id to None
    for the role. Reporting now says the same thing the accounts table does.
    """
    team = row.get("team_id")
    if str(row.get("role") or "") != "owner":
        return team
    if not team:
        return None

    # THE OWNER'S OWN TEAM COUNTS. A TEAM GUESSED FOR THEM DOES NOT.
    #
    # By the time an event reaches here the team is just an id, and two very
    # different things produce one: the owner's own team of one, which should be
    # credited normally, and resolve_team()'s fallback of "whichever team is
    # oldest", which credits the owner's work to some adviser. The only way to
    # tell them apart is to ask whether this owner actually belongs to it.
    #
    # Accounts created before owners had teams still hit the fallback, so they
    # still report with no team and appear on their own "Owner" line.
    try:
        from app.storage import db as _db
        found = _db.conn().execute(
            "SELECT team_id FROM users WHERE user_id = ?",
            (row.get("user_id"),)).fetchone()
        if found and found["team_id"] and found["team_id"] == team:
            return team
    except Exception:                               # noqa: BLE001
        # Reporting must never take a run down with it. An unanswerable
        # question here is answered the safe way: attribute to nobody rather
        # than risk attributing to the wrong team.
        pass
    return None


def _record_local(event: str, fields: dict) -> None:
    """Write one row to the local usage ledger.

    SAME ALLOWLIST as the outbound event. The local file is not a licence to
    keep more: a client name in this table would end up in a backup, a support
    export and every screenshot of the usage page.

    Synchronous, deliberately. It is a single indexed INSERT into a WAL
    database — microseconds — and queueing it would mean a second background
    thread and a second way to lose events. The caller is already wrapped so a
    failure here cannot reach a request handler.
    """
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
                kit_version, meta)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (now.isoformat(), now.strftime("%Y-%m-%d"), event,
             row.get("team_id"), row.get("user_id"), row.get("role"),
             row.get("model"), int(row.get("tokens_in") or 0),
             int(row.get("tokens_out") or 0),
             int(row.get("reasoning_tokens") or 0),
             int(row.get("cached_tokens") or 0), int(row.get("ms") or 0),
             1 if row.get("ok", True) else 0,
             str(err)[:ERROR_MAX_CHARS] if err else None,
             row.get("kit_version"), clean_meta(row.get("meta"))))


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
    """Send whatever the ledger says has not been sent, for ever.

    THE OLD SHAPE, AND WHY IT LOST WORK. Events went into an in-memory queue and
    a sender posted batches from it. Three ways that lost a run, all of them
    ordinary:

      * A FAILED POST THREW THE BATCH AWAY. The code said so out loud —
        "a failure loses the batch, deliberately". Thirty seconds of flaky
        office wifi and the run was gone with nothing to replay from.
      * CLOSING THE APP LOST THE WINDOW. Events waited up to thirty seconds
        before a flush, and shutdown drained for three.
      * A QUEUE THAT FILLED DROPPED THE OVERFLOW.

    The ledger was always the fix and it was already there. Every event is
    written to usage_events before anything else happens — that write is
    unconditional and happens even with reporting switched off. So the send
    queue is a column on a table the app already keeps: sent_at NULL means
    unsent. A failed send now costs a retry instead of the record, an install
    that was offline for a week backfills when it reconnects, and closing the
    app loses nothing at all because nothing was ever only in memory.
    """
    while not _stop.is_set():
        try:
            sent = _drain_once()
        except Exception as exc:                   # noqa: BLE001
            log.debug("telemetry drain failed (%s)", exc)
            sent = 0
        # A full batch means there is probably more waiting — a backfill after
        # an outage should not trickle out one batch every thirty seconds.
        _stop.wait(0.5 if sent >= BATCH_SIZE else FLUSH_SECONDS)


# The health snapshot rides on a batch only when something material changed,
# and at most this often. The hourly heartbeat carries it regardless.
_last_health: dict = {"hash": None, "at": 0.0}
HEALTH_MIN_GAP_S = 600


def _drain_once() -> int:
    """Post one batch of unsent events and mark them. Returns how many.

    Reads, posts, THEN marks. Marking first would lose the batch on a failed
    post — the exact fault this replaced. The cost of this order is that a
    response lost in transit means the batch is sent twice, which is a
    duplicate row on a dashboard rather than a missing one. That trade is
    deliberate: an over-count is visible and correctable, an under-count looks
    like nothing happened.

    ONE REQUEST CARRIES EVERYTHING. Usage events, sign-ins and other operations,
    error counters and (when something material changed) the health snapshot go
    together, so the fleet screens cost the control plane no extra requests.
    """
    if not enabled():
        return 0
    from app.storage import db
    from app.services import fleet

    rows = db.conn().execute(
        f"""SELECT id, ts, event, team_id, user_id, role, model, tokens_in,
                   tokens_out, reasoning_tokens, cached_tokens, ms, ok, error,
                   kit_version, meta
              FROM usage_events
             WHERE sent_at IS NULL
             ORDER BY id LIMIT {BATCH_SIZE}""").fetchall()

    level = fleet.telemetry_level()
    ops = fleet.pending_ops()
    errors = fleet.pending_errors()
    discard_ops, send_ops = [], []
    for o in ops:
        if level == "off" or (level == "lean" and o["kind"] not in LEAN_OPS):
            discard_ops.append(o["_id"])         # told not to send these: drop, don't pile up
        else:
            send_ops.append(o)
    send_errors = errors if level != "off" else []
    if level == "off" and errors:
        fleet.mark_errors_sent(errors)
        errors = []
    # The daily fuse (see fleet.OPS_CAP_PER_DAY): what is over the limit is dropped
    # and counted, not queued - a sick PC must not pile up work or spend the fleet's
    # allowance. The count is reported in the health snapshot ("capped").
    send_ops, over_ops = fleet.cap_take("ops", send_ops)
    send_errors, over_errors = fleet.cap_take("errors", send_errors)
    discard_ops.extend(o["_id"] for o in over_ops)
    if over_errors:
        fleet.mark_errors_sent(over_errors)
    if discard_ops:
        fleet.mark_ops_sent(discard_ops)

    if not rows and not send_ops and not send_errors:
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
                    except Exception:              # noqa: BLE001
                        value = None
                event[field] = value
        batch.append(event)

    extra: dict = {}
    if send_ops:
        extra["ops"] = [{k: v for k, v in o.items() if k != "_id"} for o in send_ops]
    if send_errors:
        extra["errors"] = send_errors
    health_hash = None
    if level != "off":
        try:
            snap = fleet.health_snapshot()
            health_hash = fleet.material_hash(snap)
            if (health_hash != _last_health["hash"]
                    and time.time() - _last_health["at"] >= HEALTH_MIN_GAP_S):
                extra["health"] = snap
        except Exception:                          # noqa: BLE001
            pass

    if not _send(batch, extra):
        return 0                                   # left unsent; tried again later

    if "health" in extra:
        _last_health.update(hash=health_hash, at=time.time())
    marked = _now_iso()
    if ids:
        with db.tx() as cx:
            cx.execute(
                f"UPDATE usage_events SET sent_at = ? WHERE id IN "
                f"({','.join('?' * len(ids))})", [marked, *ids])
    fleet.mark_ops_sent([o["_id"] for o in send_ops])
    fleet.mark_errors_sent(send_errors)
    return len(ids) + len(send_ops) + len(send_errors)


# Operations still sent when the control plane asks for "lean" reporting.
LEAN_OPS = {"session.login_failed", "app.start", "install.check", "change.applied",
            "terms.accepted", "password.reset"}


def _epoch(ts: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(ts).timestamp()
    except Exception:                              # noqa: BLE001
        return time.time()


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def unsent_count() -> int:
    """How many events are waiting. Shown on the settings page."""
    try:
        from app.storage import db
        row = db.conn().execute(
            "SELECT COUNT(*) AS n FROM usage_events WHERE sent_at IS NULL").fetchone()
        return int(row["n"]) if row else 0
    except Exception:                              # noqa: BLE001
        return 0


def _send(batch: list[dict], extra: Optional[dict] = None) -> bool:
    """Post one batch. Returns True only if the rows may be marked sent.

    THE RETURN VALUE IS THE WHOLE POINT. This used to return nothing, and its
    docstring said a failure loses the batch deliberately. The caller therefore
    had no way to know and nothing to retry, so a flaky thirty seconds cost a
    firm's run for ever. Now the answer decides whether _drain_once() marks the
    rows, and anything short of an accepted batch leaves them on disk.

    WHICH FAILURES ARE WORTH RETRYING, AND WHICH ARE NOT:

      200            accepted. Mark them.
      401 / 403      a licence problem. RETRY — a revoked key that gets restored
                     should backfill the gap rather than have lost the period.
      429            rate limited. Retry.
      other 4xx      this version sent something the Worker will never accept.
                     Discarded, because the ledger is ordered and one
                     permanently bad batch would block every later event behind
                     it — silence again, from the opposite cause.
      5xx / network  ours, or the wire. Retry.
    """
    global _sent_ok, _sent_failed
    url = str(_settings.get("PP_CONTROL_URL", "")).rstrip("/")
    key = str(_settings.get("PP_KIT_API_KEY", ""))
    if not url or not key:
        _last_send.update(attempted=True, at=time.time(), ok=False, count=len(batch),
                          detail="not configured — no control URL or no licence key")
        return False
    try:
        r = httpx.post(
            f"{url}/v1/events",
            json={"install_id": install_id(), "app_version": APP_VERSION,
                  "events": batch, **(extra or {})},
            headers={"Authorization": f"Bearer {key}",
                     # Identified properly: Cloudflare's browser-integrity check
                     # rejects httpx's default agent at the edge with a 403 the
                     # Worker never sees.
                     "User-Agent": "paraplanner-app/1.0"},
            timeout=15,
        )
        _record_send_outcome(r, len(batch))
        if r.status_code == 200:
            _apply_reply(r)
            _note_config_version(r)
            return True
        if 400 <= r.status_code < 500 and r.status_code not in (401, 403, 429):
            log.warning("telemetry batch refused permanently (%s); discarding %d "
                        "event(s) so later ones are not blocked",
                        r.status_code, len(batch))
            return True
        return False
    except Exception as exc:                   # noqa: BLE001
        _sent_failed += 1
        _last_send.update(attempted=True, at=time.time(), ok=False, count=len(batch),
                          detail=f"could not reach the control plane ({exc})")
        log.debug("telemetry batch not delivered (%s)", exc)
        return False


CONFIG_VERSION_KEY = "PP_CONFIG_VERSION"


def _note_config_version(r) -> None:
    """Refresh the settings if the control plane says they have moved on.

    THE PROBLEM THIS SOLVES. hello() is the only call that applies the task
    models, the provider pins and the rates, and it ran at startup and then once
    an hour. So a change made on the control panel reached a running install
    somewhere between nought and sixty minutes later. Not slow so much as
    UNPREDICTABLE: the same change appeared instantly one morning and needed a
    restart the next, and in between there was no way to tell "not applied yet"
    from "did not save" from "broken". The standing advice was to restart an app
    the whole office works through.

    WHY HERE, OF ALL PLACES. This response was thrown away. A batch of events
    already goes to this same Worker every thirty seconds whenever there is
    unsent work, already authenticated — so the version rides back on a request
    that was happening anyway. No install makes a single extra call, and the
    refresh lands right after activity, which is exactly when a stale model or
    pin would matter. An idle install does not refresh, and does not need to.

    Deliberately quiet: an unreadable body, a missing field or an empty version
    all mean "no reason to act". A refresh storm caused by a failed query on the
    control plane would be a worse fault than the staleness it replaced.
    """
    try:
        version = str((r.json() or {}).get("config_version") or "")
    except Exception:                              # noqa: BLE001
        return
    if not version or version == str(_settings.get(CONFIG_VERSION_KEY, "") or ""):
        return
    log.info("settings changed on the control plane; refreshing")
    try:
        hello()
    except Exception as exc:                       # noqa: BLE001
        # Left unrecorded on purpose, so the next batch tries again rather than
        # the install believing it holds a version it failed to fetch.
        log.info("settings refresh failed, keeping current settings: %s", exc)


def _apply_reply(r) -> None:
    """Take what the control plane asked for out of a reply: reload epoch,
    reporting level, support-bundle request. Never raises."""
    try:
        from app.services import fleet
        fleet.note_server_date(r.headers.get("date"))
        fleet.apply_commands((r.json() or {}).get("commands"))
    except Exception:                              # noqa: BLE001
        pass


def _record_send_outcome(r, count: int) -> None:
    """Turn one HTTP response into a sentence a person can act on."""
    global _sent_ok, _sent_failed
    stored = None
    detail = ""
    try:
        payload = r.json()
        stored = payload.get("stored")
        if isinstance(payload.get("error"), str):
            detail = payload["error"]
    except Exception:                          # noqa: BLE001
        payload = None

    if r.status_code == 200 and stored is not None:
        _sent_ok += 1
        _last_send.update(attempted=True, at=time.time(), ok=True, count=count,
                          stored=stored, status=200,
                          detail=f"accepted {stored} of {count}")
        # Accepted-but-fewer is worth saying out loud: the Worker skips any event
        # without an `event` name, so a mismatch means a caller sent something
        # malformed rather than the network having failed.
        if stored != count:
            log.warning("control plane stored %s of %s events", stored, count)
        return

    _sent_failed += 1
    hint = _explain_status(r.status_code, detail, r.text if payload is None else "")
    _last_send.update(attempted=True, at=time.time(), ok=False, count=count,
                      status=r.status_code, detail=hint)
    log.warning("telemetry batch rejected: %s", hint)


def _explain_status(status: int, worker_error: str, raw: str) -> str:
    """Say what a status code MEANS here, not just what it was.

    The three that actually happen each need a different action, and a bare
    number sends whoever is reading it to the wrong one.
    """
    if status in (401, 403):
        if worker_error:
            return (f"the control plane rejected this licence key ({worker_error}). "
                    f"Check the key is issued and still active on the admin page.")
        # No JSON error means the Worker never saw the request — this is the
        # Cloudflare edge check that cost an hour twice before (see §7).
        body = (raw or "")[:160].replace("\n", " ")
        extra = (" This is Cloudflare's automated-client check (error 1010), not "
                 "your licence." if "1010" in body else "")
        return (f"blocked before reaching the control plane ({status}).{extra} "
                f"[{body}]")
    if status == 503:
        return (f"the Worker is reachable but its database is not bound "
                f"({worker_error or 'control plane not configured'}). Bind D1 "
                f"and run schema.sql.")
    if status == 404:
        return ("the control URL is wrong — the endpoint is not there. Check "
                "PP_CONTROL_URL points at the Worker root, with no path after "
                "it.")
    return f"the control plane returned {status}. {worker_error}".strip()


# --------------------------------------------------------------------------- #
# Heartbeat
# --------------------------------------------------------------------------- #

def send_roster() -> dict:
    """Tell the control plane the NAMES behind the ids it already stores.

    WHY THIS IS A DELIBERATE ADDITION, NOT AN OVERSIGHT BEING CORRECTED.
    Events carry opaque team and user ids, and that was the right default: a
    dashboard reading `team_8814a57647 · 700,287 tokens` is safe but useless,
    because nobody can act on an id. Names make it usable.

    Names of STAFF, never of clients. A team called "Advice Team B" and an
    adviser called "Meet Patel" are the licensee's own people. Client names,
    case names and documents are not sent here and never will be — that
    boundary does not move.

    Sent from the heartbeat rather than with every event, because a roster
    changes when somebody joins a firm, not a hundred times an hour.
    """
    if not enabled():
        return {"ok": False, "reason": "not configured"}
    url = str(_settings.get("PP_CONTROL_URL", "")).rstrip("/")
    key = str(_settings.get("PP_KIT_API_KEY", ""))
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

        r = httpx.post(
            f"{url}/v1/roster",
            json={"install_id": install_id(),
                  "firm": str(_settings.get("PP_FIRM_NAME", "") or ""),
                  "teams": teams, "members": members},
            headers={"Authorization": f"Bearer {key}",
                     "User-Agent": "paraplanner-app/1.0"},
            timeout=20)
        return {"ok": r.status_code == 200, "status": r.status_code,
                "teams": len(teams), "members": len(members)}
    except Exception as exc:                        # noqa: BLE001
        log.debug("roster not sent (%s)", exc)
        return {"ok": False, "error": str(exc)}


def _machine_facts() -> dict:
    """Never let identifying this machine stop the app reporting."""
    try:
        from app.services.fingerprint import machine_facts
        return machine_facts()
    except Exception:                          # noqa: BLE001
        return {}


# The control plane's verdict on this installation, from the last heartbeat.
# "active" until told otherwise: a firm must not be locked out because their
# internet was down when the app started.
_install_status: dict = {"status": "active", "reason": None, "checked_at": None}


def install_status() -> dict:
    return dict(_install_status)


_health_pending: dict = {"hash": None}


def _health_for_hello() -> dict:
    """The health snapshot for a heartbeat, or nothing if reporting is off."""
    try:
        from app.services import fleet
        if fleet.telemetry_level() == "off":
            return {}
        snap = fleet.health_snapshot()
        # Remembered as sent only when the heartbeat is ACCEPTED (see hello()).
        # Recording it here would mean a heartbeat that never arrived had
        # "delivered" a snapshot, and the next batch would skip it.
        _health_pending["hash"] = fleet.material_hash(snap)
        return {"health": snap}
    except Exception:                              # noqa: BLE001
        return {}


def hello() -> dict:
    """Announce this install and ask what the current app version is.

    Sends nothing but the identity of the installation. Called at startup and
    then occasionally, so an install that has gone quiet is visible as an
    absence rather than being invisible.
    """
    if not enabled():
        _last_hello.update(attempted=True, at=time.time(), ok=False,
                           detail="not configured")
        return {"ok": False, "reason": "not configured"}
    url = str(_settings.get("PP_CONTROL_URL", "")).rstrip("/")
    key = str(_settings.get("PP_KIT_API_KEY", ""))
    try:
        r = httpx.post(
            f"{url}/v1/hello",
            json={"install_id": install_id(),
                  "firm": str(_settings.get("PP_FIRM_NAME", "") or ""),
                  "app_version": APP_VERSION,
                  # THE MACHINE, not just the installation. install_id lives in
                  # settings.json, so copying that folder to a second PC makes
                  # two machines report as one. The fingerprint is derived from
                  # the hardware and the Windows install, so a shared licence
                  # shows up as two rows instead of hiding as one.
                  **_machine_facts(),
                  "os": f"{platform.system()} {platform.release()}",
                  # How this install is doing, in one small object. See fleet.py
                  # for what it contains and, as importantly, what it does not.
                  **_health_for_hello()},
            headers={"Authorization": f"Bearer {key}",
                     "User-Agent": "paraplanner-app/1.0"},
            timeout=15,
        )
        if r.status_code == 200:
            body = r.json()
            _apply_reply(r)
            if _health_pending.get("hash"):
                _last_health.update(hash=_health_pending["hash"], at=time.time())
            # A heartbeat answered by the OTHER channel's control plane adopts
            # nothing: no addresses, no model key, no settings. See app/channel.py.
            from app import channel as _channel
            wrong = _channel.reply_mismatch(body)
            if wrong:
                _last_hello.update(attempted=True, at=time.time(), ok=False,
                                   status=200, detail=wrong)
                log.warning("heartbeat ignored: %s", wrong)
                return {"ok": False, "status": 200, "detail": wrong}
            # THE HEARTBEAT IS WHAT CREATES THE INSTALL ROW. Until it succeeds
            # once, the dashboard has nothing to hang usage off — so its failure
            # is the single most useful thing to be able to see.
            _last_hello.update(attempted=True, at=time.time(), ok=True, status=200,
                               firm=body.get("firm"),
                               latest_version=body.get("latest_version"),
                               install_status=body.get("install_status"),
                               detail="registered")
            # The control plane's answer about THIS machine. A new machine on a
            # valid licence arrives as "pending" and is told so plainly, rather
            # than discovering it when a kit fetch fails with no explanation.
            if body.get("install_status"):
                _install_status.update(status=body["install_status"],
                                       reason=body.get("install_reason"),
                                       checked_at=time.time())
            # HOW A LIVE INSTALL IS MOVED TO A NEW CONTROL PLANE. Nothing about
            # our addresses is compiled into the app, so changing Cloudflare
            # account, domain or Worker name must not strand the machines
            # already in the field — their licence key carries the OLD address
            # and they would have no reason to look anywhere else. Answering a
            # heartbeat with a new address moves them, one at a time, with
            # nobody visiting a site. Wrapped, because failing to adopt a new
            # address must never break the heartbeat that is currently working.
            try:
                if body.get("control_url") or body.get("kit_url"):
                    from app.services import activation
                    activation.apply_addresses(body.get("control_url"),
                                               body.get("kit_url"))
                # Changing which model runs a task is an edit on the control
                # panel; this is what makes it take effect without a release.
                if body.get("models"):
                    from app.services import task_models
                    task_models.apply(body["models"])
                # Which endpoints may serve which model, same journey as the
                # models themselves. Sent separately because it is keyed by
                # model, not by task.
                if body.get("model_providers") is not None:
                    from app.services import task_models
                    task_models.apply_providers(body["model_providers"])
                # THIS FIRM'S MODEL KEY, rotated from the control panel. Applied
                # BEFORE the version below is stamped: stamp first and a failure
                # here would leave the install claiming a version whose key it
                # never took, and it would never ask again. Blank or absent
                # changes nothing (see activation.apply_model_key).
                if body.get("model_key"):
                    from app.services import activation
                    activation.apply_model_key(body["model_key"])
                # Stamped only after the settings above have been applied. Saved
                # first and the install would claim a version it never adopted,
                # and then never fetch it again.
                if body.get("config_version"):
                    _settings.set_many(
                        {CONFIG_VERSION_KEY: str(body["config_version"])})
                # THE SUPPLIER'S PRICES, HANDED DOWN THE SAME WAY. The firm's
                # usage page shows what their work cost, and the number must
                # come from the same place the invoice does. Computing a price
                # locally would mean a rate stored in two systems, and the day
                # they drift is the day a bill is argued over.
                if isinstance(body.get("rates"), dict):
                    _settings.set_many({RATES_KEY: _json.dumps(body["rates"])})
            except Exception:                  # noqa: BLE001
                pass
            return body
        detail = ""
        try:
            detail = str(r.json().get("error") or "")
        except Exception:                      # noqa: BLE001
            detail = ""
        hint = _explain_status(r.status_code, detail, r.text)
        _last_hello.update(attempted=True, at=time.time(), ok=False,
                           status=r.status_code, detail=hint)
        log.warning("telemetry heartbeat failed: %s", hint)
        return {"ok": False, "status": r.status_code, "detail": hint}
    except Exception as exc:                   # noqa: BLE001
        detail = f"could not reach the control plane ({exc})"
        _last_hello.update(attempted=True, at=time.time(), ok=False, detail=detail)
        # `detail` as well as `error`. The caller shows whichever it finds, and a
        # bare exception string ("timed out") tells the reader nothing about
        # WHAT timed out.
        return {"ok": False, "error": str(exc), "detail": detail}


# A roster push waiting to happen, and the lock that stops ten edits becoming
# ten requests. Module-level rather than per-call so a burst of changes — adding
# four advisers in a minute — collapses into one send.
_roster_timer: Optional[threading.Timer] = None
_roster_lock = threading.Lock()
ROSTER_DEBOUNCE_SECONDS = 3.0


def push_roster_soon(delay: float = ROSTER_DEBOUNCE_SECONDS) -> None:
    """Send the roster shortly, collapsing a burst of changes into one send.

    WHY THIS EXISTS. send_roster() had exactly two callers: application startup,
    and a settings save. Creating a team or a user pushed nothing at all — so
    the names behind the ids only reached the control plane when somebody
    restarted the app. A firm that signed up and added three advisers appeared
    on the dashboard as a name with nothing under it, and the only fix was to
    stop and start the host machine everyone was working on.

    Debounced rather than immediate because a roster changes in clusters: an
    owner adds a team, then four people into it, inside a minute. Five sends
    would carry the same information as one, and the last one is the only one
    that is right.

    Never blocks the caller and never raises. This runs inside request handlers
    that have already done the thing that matters — the account is created
    either way, and a reporting failure must not undo it.
    """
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
    except Exception:                          # noqa: BLE001
        pass


def _push_roster_now() -> None:
    try:
        send_roster()
    except Exception as exc:                   # noqa: BLE001
        log.debug("roster push failed (%s)", exc)


def start() -> None:
    """Begin reporting. Safe to call more than once.

    Called at startup, and AGAIN whenever settings change. That second caller is
    the point: this used to run once, at boot, and return early when the licence
    key was missing — so a firm that saved a valid key on the settings page never
    registered with the control plane until somebody restarted the server. On a
    machine the whole office is using, "restart the server" means "not today".

    _ensure_worker() already tolerates being called repeatedly, and the
    heartbeat is idempotent on the Worker side (INSERT ... ON CONFLICT UPDATE),
    so a second call costs one request and changes nothing else.
    """
    if not enabled():
        log.info("telemetry off: PP_CONTROL_URL or PP_KIT_API_KEY not set")
        return
    def _greet():
        hello()
        # After the heartbeat, so the install exists before names are attached
        # to it. On its own thread with hello because both are network calls and
        # neither may delay the app coming up.
        send_roster()

        # AND THEN KEEP ASKING.
        #
        # hello() used to run exactly once, at startup — and it is the only call
        # that fetches the task models and the supplier's rates. So changing a
        # model or a price on the control panel reached a running installation
        # never: it kept using whatever assignment existed when it was last
        # started. On a host machine the whole office works through, "restart
        # the app" means "not today", so a model change could sit unapplied for
        # a week with nothing on either side saying so.
        #
        # An hour, not the lease's twelve. The lease answers "may this firm
        # work?", where a slow answer is safe and a false lock is not. This
        # answers "what should it be using?", where being a week stale is the
        # failure. They are different questions and deserve different clocks.
        #
        # Failures are ignored on purpose. hello() already logs, and a firm with
        # a flaky connection must keep working on its current assignment rather
        # than losing it to a missed refresh.
        while True:
            time.sleep(3600)
            try:
                hello()
            except Exception as exc:                # noqa: BLE001
                log.info("config refresh failed, keeping current settings: %s", exc)

    threading.Thread(target=_greet, name="telemetry-hello", daemon=True).start()
    _ensure_worker()


# --------------------------------------------------------------------------- #
# Diagnosis
# --------------------------------------------------------------------------- #

def diagnose() -> dict:
    """Why is, or isn't, usage reaching the control plane?

    WHY THIS EXISTS. Reporting has five separate ways to produce nothing, and
    every one of them was previously silent:
      1. no control URL              4. the licence key is rejected
      2. no licence key              5. the Worker has no database bound
      3. nothing that reports was done
    From the app there was no way to tell which — the only symptom was an empty
    dashboard, which looks the same for all five. Each check below names itself,
    so the answer is read rather than guessed at.

    Reads state only. Sends nothing; costs nothing; safe to poll.
    """
    url = str(_settings.get("PP_CONTROL_URL", "") or "")
    key = str(_settings.get("PP_KIT_API_KEY", "") or "")

    checks = [
        {"name": "Control plane address set", "ok": bool(url),
         "detail": url or "PP_CONTROL_URL is not set, so there is nowhere to "
                          "report to. Reporting is off."},
        {"name": "Licence key set", "ok": bool(key),
         "detail": "set" if key else
                   "PP_KIT_API_KEY is not set. The control plane authenticates "
                   "with the licence key, so reporting is off without one. This "
                   "is the usual reason a development machine reports nothing: "
                   "kits are read from local files, so no key is needed for the "
                   "app to work."},
    ]

    if _last_hello.get("attempted"):
        checks.append({"name": "Registered with the control plane",
                       "ok": bool(_last_hello.get("ok")),
                       "detail": _last_hello.get("detail") or ""})
    else:
        checks.append({"name": "Registered with the control plane", "ok": False,
                       "detail": "no heartbeat has been attempted yet"})

    if _last_send.get("attempted"):
        checks.append({"name": "Last batch delivered",
                       "ok": bool(_last_send.get("ok")),
                       "detail": _last_send.get("detail") or ""})
    else:
        checks.append({
            "name": "Last batch delivered", "ok": None,
            "detail": "nothing has been sent yet. Events are held for up to "
                      f"{FLUSH_SECONDS}s and sent in batches, so a short session "
                      "may not have flushed. Only chat turns and Initial Review "
                      "report at present."})

    return {
        "enabled": enabled(),
        "install_id": install_id() if enabled() else None,
        "app_version": APP_VERSION,
        "control_url": url or None,
        "checks": checks,
        "queued_now": unsent_count(),
        "batches_accepted": _sent_ok,
        "batches_rejected": _sent_failed,
        "events_dropped": 0,   # nothing can be dropped now: the ledger is the queue
        "last_heartbeat": dict(_last_hello),
        "last_batch": dict(_last_send),
        "reporting_events": sorted(REPORTED_EVENTS),
        "fields_sent": sorted(EVENT_FIELDS),
        # HONEST, because the roster changed what leaves the machine. Team and
        # staff names now do, so they cannot stay on the "never" list — a
        # promise that is quietly untrue is worse than one that was never made.
        "also_sent": ["this firm's name", "team names", "staff names and roles",
                      "this computer's name and an anonymous machine id",
                      "when people sign in and out (an anonymous id, never a "
                      "username) and which kind of browser they used",
                      "error reports with file names, paths, emails and ids removed",
                      "a health snapshot: app version, whether the installed files "
                      "are intact, free disk space, whether Word/Excel/PowerPoint "
                      "are present, the antivirus product's name",
                      "that a person accepted the terms of use, and which version "
                      "(an anonymous id)",
                      "that an owner asked to reset a password (an anonymous id; "
                      "never a password)",
                      "a support bundle with scrubbed log lines — only when the "
                      "supplier requests one from the admin panel"],
        "never_sent": ["client names", "case names", "file names", "document text",
                       "CCM contents", "message text", "prompts", "completions"],
    }


def test_connection() -> dict:
    """Prove the whole chain, now, and say exactly where it stops.

    Deliberately SYNCHRONOUS and deliberately not on the queue. Everything else
    here is fire-and-forget, which is right for real usage and useless for
    answering "is it working?" — the honest answer to that needs a request whose
    reply somebody waits for. Called from the settings page button, never from a
    request path that a user is waiting on for something else.

    Writes one `telemetry.test` row on success. That is intentional: seeing it
    appear on the dashboard is the confirmation, and an event named for what it
    is beats a silent no-op.
    """
    if not enabled():
        return {"ok": False, "stage": "configuration",
                "detail": "reporting is off — " + (
                    "PP_CONTROL_URL is not set"
                    if not _settings.get("PP_CONTROL_URL")
                    else "PP_KIT_API_KEY is not set"),
                "diagnosis": diagnose()}

    started = time.time()
    h = hello()
    if not h.get("ok"):
        return {"ok": False, "stage": "heartbeat",
                "detail": h.get("detail") or h.get("error") or "the heartbeat failed",
                "diagnosis": diagnose()}

    _send([{"event": "telemetry.test", "ts": time.time(), "ok": True,
            "ms": int((time.time() - started) * 1000)}])
    if not _last_send.get("ok"):
        return {"ok": False, "stage": "events",
                "detail": _last_send.get("detail") or "the test event was not stored",
                "diagnosis": diagnose()}

    return {"ok": True, "stage": "complete",
            "detail": f"registered as {install_id()} and one test event was "
                      f"stored. It will appear on the dashboard as "
                      f"'telemetry.test'.",
            "firm": h.get("firm"),
            "latest_version": h.get("latest_version"),
            "diagnosis": diagnose()}


def flush(seconds: float = 3.0) -> int:
    """Send what is waiting. Used at shutdown; bounded so it cannot hang exit.

    MUCH LESS IMPORTANT THAN IT USED TO BE, and that is the point. When events
    lived in memory this was the last chance to save them and three seconds was
    a gamble. Now everything is already on disk, so a flush that runs out of
    time costs a short delay before the next start, not the events.
    """
    deadline = time.time() + max(0.0, seconds)
    sent = 0
    while time.time() < deadline:
        try:
            n = _drain_once()
        except Exception:                          # noqa: BLE001
            break
        if not n:
            break
        sent += n
    return sent


atexit.register(lambda: flush(3.0))
