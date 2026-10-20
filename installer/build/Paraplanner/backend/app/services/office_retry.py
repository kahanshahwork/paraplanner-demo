"""
Telling "Word is busy" from "Word is broken", and what to do about each.

WHY THIS EXISTS. One Word instance is kept for a whole batch of documents. Word
can answer a call with "Call was rejected by callee" (-2147418111) when it is
momentarily busy — still closing the previous document, a dialog waiting, or just
slow. The conversion code treated that as the end of the document, and — worse —
never recovered: once an instance had got into that state, every later document
in the batch failed the same way. The documents were fine; the instance was not.

THE RULES.
  busy   Word refused the call but is alive. Wait and try the same call again,
         a few times, with growing pauses. This is the standard way to talk to
         Word and costs nothing when Word is not busy.
  dead   The instance is gone or unreachable ("RPC server is unavailable",
         disconnected). Waiting will not help. The caller starts a fresh instance
         — only the one this app started — and tries the document once more.
  other  A real problem with the document (password, corrupt file). Never retried:
         trying again would only repeat a refusal, or hide it.

This module has no Office dependency, so the rules are testable anywhere.
"""
from __future__ import annotations

import re
import time
from typing import Callable, Optional, TypeVar

T = TypeVar("T")

# HRESULTs, as pywin32 reports them (signed).
RPC_E_CALL_REJECTED = -2147418111        # 0x80010001
RPC_E_SERVERCALL_RETRYLATER = -2147417846  # 0x8001010A
BUSY_CODES = {RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER}

RPC_S_SERVER_UNAVAILABLE = -2147023174   # 0x800706BA
RPC_S_CALL_FAILED = -2147023170          # 0x800706BE
RPC_E_DISCONNECTED = -2147417848         # 0x80010108
RPC_E_SERVER_DIED = -2147417847          # 0x80010109
DEAD_CODES = {RPC_S_SERVER_UNAVAILABLE, RPC_S_CALL_FAILED, RPC_E_DISCONNECTED, RPC_E_SERVER_DIED}

# Pauses between attempts. Four retries, about 7.5 seconds in all: long enough
# for Word to finish closing a document, short enough that a genuinely stuck
# instance is recycled rather than waited on.
DEFAULT_DELAYS = (0.5, 1.0, 2.0, 4.0)

_NUM = re.compile(r"\(?(-\d{9,10})\b")


def _codes_of(exc: BaseException) -> set[int]:
    """Every HRESULT-looking number attached to this error or what it wraps."""
    found: set[int] = set()
    seen = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        for attr in ("hresult",):
            v = getattr(cur, attr, None)
            if isinstance(v, int):
                found.add(v)
        args = getattr(cur, "args", ())
        if args and isinstance(args[0], int):
            found.add(args[0])
        # a COM error carries (hresult, text, (… , scode)) — take the scode too
        for a in args:
            if isinstance(a, tuple) and a and isinstance(a[-1], int):
                found.add(a[-1])
        found.update(int(m) for m in _NUM.findall(str(cur)))
        cur = cur.__cause__ or cur.__context__
    return found


def classify(exc: BaseException) -> Optional[str]:
    """→ "busy", "dead" or None."""
    codes = _codes_of(exc)
    if codes & DEAD_CODES:
        return "dead"
    if codes & BUSY_CODES:
        return "busy"
    text = str(exc).lower()
    if "rpc server is unavailable" in text or "rpc server is not available" in text:
        return "dead"
    if "call was rejected by callee" in text or "application is busy" in text:
        return "busy"
    return None


def describe(exc: BaseException) -> str:
    """What to put in a log line: Word's own error number (str(exc) alone often
    carries only the name of the call — "Word.Application.Quit" — and nothing about
    why it failed) and which rule it falls under."""
    codes = sorted(_codes_of(exc))
    bits = []
    if codes:
        bits.append("HRESULT " + ", ".join(str(c) for c in codes[:2]))
    kind = classify(exc)
    if kind:
        bits.append(kind)
    return ", ".join(bits) or type(exc).__name__


def quit_app(app, label: str, log, *, delays=(0.5, 1.0),
             sleep: Callable[[float], None] = time.sleep) -> bool:
    """Ask Word/Excel to quit. → True if it did.

    A busy instance (still closing a document, a dialog up) is asked again briefly.
    One that is already gone is not a problem and is not logged as one. Anything
    else is a warning that says WHY (the error number) — and the caller ends the
    process by its pid regardless, so a refused Quit never leaves Office behind."""
    try:
        call_with_retry(app.Quit, delays=delays, sleep=sleep)
        return True
    except Exception as exc:                          # noqa: BLE001
        if classify(exc) == "dead":
            log.info("%s was already gone when asked to quit (%s)", label, describe(exc))
        else:
            log.warning("%s would not quit (%s): %s — ending it by process id instead",
                        label, describe(exc), exc)
        return False


def call_with_retry(fn: Callable[[], T], *, delays=DEFAULT_DELAYS,
                    sleep: Callable[[float], None] = time.sleep,
                    on_retry: Optional[Callable[[int, BaseException], None]] = None) -> T:
    """Call `fn`; if Word says it is busy, wait and call it again.

    Only "busy" is retried. Anything else — including a dead instance — is raised
    at once, because waiting cannot fix it and the caller has a better remedy."""
    attempt = 0
    while True:
        try:
            return fn()
        except Exception as exc:                  # noqa: BLE001
            if classify(exc) != "busy" or attempt >= len(delays):
                raise
            if on_retry is not None:
                on_retry(attempt + 1, exc)
            sleep(delays[attempt])
            attempt += 1
