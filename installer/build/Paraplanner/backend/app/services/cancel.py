"""
Cancelling a run that is already underway.

WHY A REGISTRY AND NOT request.is_disconnected()

The streaming endpoints are sync generators. Starlette runs those in a thread
pool, and a blocking thread cannot be cancelled from outside — an aborted fetch
in the browser tears down the connection and the generator carries on to the
end, still pulling tokens from the provider and still being billed for them.
That is what "Stop" did before this: it stopped the text appearing and nothing
else, on exactly the runs expensive enough to want stopping.

So cancellation is cooperative. The client names its run, the generator checks
between chunks, and stopping is an explicit request rather than an inference
drawn from a dropped socket. That also covers the case a disconnect never
would: someone closing the tab, or walking away, while a 10-minute review runs.

WHAT A CANCELLED RUN COSTS. Whatever it had already spent. The tokens are gone
the moment the provider produced them, so a cancelled run is recorded as a run
that happened and failed, with its real token counts — not erased. A usage
dashboard that hides cancelled work understates the bill.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

log = logging.getLogger("paraplanner.cancel")

# run_id -> {"event": Event, "user_id": str, "started": float, "what": str}
_runs: dict[str, dict] = {}
_lock = threading.Lock()

# A run left in the registry is a few hundred bytes; a server running for weeks
# with nobody clearing them is a slow leak. Anything older than this is swept on
# the next registration — no timer thread for something this small.
_MAX_AGE_SECONDS = 6 * 60 * 60


class CancelToken:
    """Handed to a generator. Ask it, between chunks, whether to stop."""

    def __init__(self, run_id: str, event: threading.Event) -> None:
        self.run_id = run_id
        self._event = event

    def cancelled(self) -> bool:
        return self._event.is_set()

    def __bool__(self) -> bool:                    # `if token:` reads wrong
        raise TypeError("call token.cancelled(), not bool(token)")


def _sweep_locked() -> None:
    cutoff = time.time() - _MAX_AGE_SECONDS
    for run_id in [k for k, v in _runs.items() if v["started"] < cutoff]:
        _runs.pop(run_id, None)


def begin(run_id: Optional[str], user_id: str, what: str) -> Optional[CancelToken]:
    """Register a cancellable run. Returns None when the client did not name one.

    None rather than a dummy token, so a caller that forgets to pass run_id gets
    the old uninterruptible behaviour rather than a token that silently never
    fires — the second is harder to notice and harder to debug.
    """
    if not run_id:
        return None
    event = threading.Event()
    with _lock:
        _sweep_locked()
        _runs[run_id] = {"event": event, "user_id": user_id,
                         "started": time.time(), "what": what}
    return CancelToken(run_id, event)


def cancel(run_id: str, user_id: str) -> bool:
    """Ask a run to stop. Only the person who started it may.

    Not a permission check bolted on: run ids are unguessable, but a shared
    machine means several people are signed in at once, and one adviser
    stopping another's ten-minute review by mistake is a real way to lose work.
    """
    with _lock:
        run = _runs.get(run_id)
        if not run or run["user_id"] != user_id:
            return False
        run["event"].set()
    log.info("run %s (%s) cancelled by %s", run_id, run["what"], user_id)
    return True


def end(run_id: Optional[str]) -> None:
    """Finished, however it finished. Always call this — a finally is the place."""
    if not run_id:
        return
    with _lock:
        _runs.pop(run_id, None)


def active(user_id: str) -> list[dict]:
    """What this person currently has running. For the UI, and for support."""
    with _lock:
        return [{"run_id": k, "what": v["what"],
                 "seconds": int(time.time() - v["started"])}
                for k, v in _runs.items() if v["user_id"] == user_id]


def count() -> int:
    """How many runs are going right now, for anyone. The updater asks this (via
    /health/idle) so it never restarts the app in the middle of someone's review."""
    with _lock:
        _sweep_locked()
        return len(_runs)
