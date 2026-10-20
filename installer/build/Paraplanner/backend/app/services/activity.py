"""
What is running, and what has just finished - for the pets.

A pet is one case's run, drawn as Orin at a little screen on the desktop. This
module is the memory behind it: who is working on which case, for how long, and
how it ended.

WHY THIS IS NOT services/cancel.py. The cancel registry exists to STOP a run, so
it only knows runs the browser named (run_id is optional), and it forgets a run
the moment it ends. A pet needs the opposite on both counts: every run, named or
not, and the ending kept for a while so "done" and "failed" can be shown after
the work stops. Keeping the two apart also means a mistake here can never change
what Stop does.

IT MUST NEVER BREAK A RUN. Every public function swallows its own errors. A
pet that cannot be drawn is a nuisance; a review that dies because the pet
registry raised would be a real failure caused by a decoration.

WHAT IS KEPT. In memory only, nothing written to disk: the case's name, which
screen of the app was running it, when it started and how it ended. No document
text, no figures, no model output. A restart of the app forgets everything.

WHOSE RUNS. `local` says the request came from this very PC (the browser on the
machine the app is installed on). The desktop overlay shows ONLY those: it draws
on this PC's screen, and a colleague's run from another PC is not something to
put on it.
"""
from __future__ import annotations

import logging
import socket
import threading
import time
import uuid
from typing import Optional

log = logging.getLogger("paraplanner.activity")

WORKING, DONE, FAILED, STOPPED = "working", "done", "failed", "stopped"
ENDINGS = (DONE, FAILED, STOPPED)

# An ended run stays listed this long, then is forgotten. The overlay decides how
# much of that to show (a finished pet lingers briefly; a failed one longer).
KEEP_ENDED_SECONDS = 300
# A run that never reported an ending (a crash between start and finish) is dropped
# rather than shown as working for ever.
MAX_RUNNING_SECONDS = 6 * 60 * 60

_runs: dict[str, dict] = {}
_lock = threading.Lock()
_order = 0                                    # start order, for "Case 1", "Case 2"


# --------------------------------------------------------------- locality -----
_own_cache: dict = {"at": 0.0, "addrs": set()}


def _own_addresses() -> set[str]:
    """This PC's own addresses, so a browser that opened the app by the PC's
    network address (not 'localhost') still counts as this PC. Cached for a
    minute: it is looked up on every run, and the answer rarely changes."""
    now = time.time()
    if now - _own_cache["at"] < 60:
        return _own_cache["addrs"]
    addrs = {"127.0.0.1", "::1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            addrs.add(info[4][0])
    except Exception:                                          # noqa: BLE001
        pass
    _own_cache.update(at=now, addrs=addrs)
    return addrs


def is_local_host(host: Optional[str]) -> bool:
    """Is this client address the PC the app runs on?"""
    if not host:
        return False
    host = host.split("%", 1)[0]               # an IPv6 scope id
    if host.startswith("::ffff:"):             # IPv4 seen through an IPv6 socket
        host = host[7:]
    return host in _own_addresses()


def request_is_local(request) -> bool:
    try:
        client = getattr(request, "client", None)
        return is_local_host(getattr(client, "host", None))
    except Exception:                                          # noqa: BLE001
        return False


# ------------------------------------------------------------------ names -----
def case_label(team_id: str, client_id: Optional[str], case_id: Optional[str]) -> str:
    """'Patel - Retirement review' for a case; '' when it cannot be worked out.

    Never raises. A name that cannot be read is shown as 'Untitled case' by the
    pet, which is still better than no pet.
    """
    try:
        if not case_id:
            return ""
        from app.storage.repositories import CaseRepo, ClientRepo
        if not client_id:
            from app.services.soa import resolve_case
            found = resolve_case(case_id, team_id)
            if not found:
                return ""
            client_id, case = found["client_id"], found["case"]
        else:
            case = CaseRepo(team_id).get(client_id, case_id)
        client = ClientRepo(team_id).get(client_id)
        case_name = (getattr(case, "name", "") or "").strip()
        client_name = (getattr(client, "display_name", "") or "").strip()
        if client_name and case_name:
            return f"{client_name} — {case_name}"
        return case_name or client_name
    except Exception:                                          # noqa: BLE001
        return ""


# Where a click on the pet should take the person. Relative to the app's address.
_PAGES = {"Chat reply": "", "Prepare": "/extract", "Extraction": "/extract", "Initial review": "/review"}


def page_for(what: str, client_id: Optional[str], case_id: Optional[str]) -> str:
    if not (client_id and case_id):
        return "/chat"
    return f"/clients/{client_id}/cases/{case_id}{_PAGES.get(what, '')}"


# ------------------------------------------------------------------- runs -----
def _sweep_locked(now: float) -> None:
    for key in list(_runs):
        r = _runs[key]
        if r["ended"] is not None:
            if now - r["ended"] > KEEP_ENDED_SECONDS:
                _runs.pop(key, None)
        elif now - r["started"] > MAX_RUNNING_SECONDS:
            _runs.pop(key, None)


def start(user_id: str, what: str, *, team_id: str = "", client_id: Optional[str] = None,
          case_id: Optional[str] = None, local: bool = False) -> Optional[str]:
    """A run has begun. Returns a key to finish it with, or None (never raises)."""
    global _order
    try:
        if case_id and not client_id:
            # a chat knows only the case; the name and the page to open need the client
            try:
                from app.services.soa import resolve_case
                found = resolve_case(case_id, team_id)
                client_id = found["client_id"] if found else None
            except Exception:                                  # noqa: BLE001
                client_id = None
        label = case_label(team_id, client_id, case_id) if (case_id and client_id) else ""
        key = uuid.uuid4().hex[:12]
        now = time.time()
        with _lock:
            _sweep_locked(now)
            _order += 1
            _runs[key] = {"key": key, "user_id": user_id, "what": what, "name": label or
                          ("General chat" if not case_id else ""),
                          "page": page_for(what, client_id, case_id), "started": now,
                          "ended": None, "outcome": WORKING, "local": bool(local), "n": _order}
        return key
    except Exception:                                          # noqa: BLE001
        log.exception("activity.start failed (ignored)")
        return None


def finish(key: Optional[str], outcome: str) -> None:
    """The run ended: 'done', 'failed' or 'stopped'. Safe to call twice, or with None."""
    if not key:
        return
    try:
        if outcome not in ENDINGS:
            outcome = FAILED
        with _lock:
            r = _runs.get(key)
            if r and r["ended"] is None:
                r["ended"] = time.time()
                r["outcome"] = outcome
    except Exception:                                          # noqa: BLE001
        log.exception("activity.finish failed (ignored)")


def outcome_of(seen: dict) -> str:
    """How a run that tracks `_seen` (ok / error) ended. An empty record means the
    stream was closed before any ending was reached - the person closed the tab or
    the connection dropped - which is a stop, not a failure."""
    if not seen:
        return STOPPED
    if seen.get("ok"):
        return DONE
    if seen.get("error") == "cancelled":
        return STOPPED
    return FAILED


def snapshot(*, local_only: bool = True, hide_names: bool = False) -> list[dict]:
    """The runs to show, oldest first so pets keep their places as others come and go."""
    out = []
    try:
        now = time.time()
        with _lock:
            _sweep_locked(now)
            rows = sorted(_runs.values(), key=lambda r: r["started"])
            for r in rows:
                if local_only and not r["local"]:
                    continue
                ended = r["ended"]
                name = r["name"] or "Untitled case"
                if hide_names:
                    name = f"Case {r['n']}"
                out.append({
                    "id": r["key"], "name": name, "task": r["what"], "state": r["outcome"],
                    "seconds": int(now - r["started"]) if ended is None else None,
                    "ended_ago": None if ended is None else max(0, int(now - ended)),
                    "page": r["page"],
                })
    except Exception:                                          # noqa: BLE001
        log.exception("activity.snapshot failed (ignored)")
    return out


def reset() -> None:
    """For tests."""
    global _order
    with _lock:
        _runs.clear()
        _order = 0
