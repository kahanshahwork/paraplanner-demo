"""
Zero data retention, on every AI call.

Every request to the AI service says `zdr` and `data_collection: deny`, with or without a
file, first time or retried. There is no setting that changes it. Where the chosen model is
not offered that way, the run stops and nothing is sent.

This is the only place the rule is written. tests/privacy_test.py fails if a request is made
without passing through `apply`.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from app.services import net

log = logging.getLogger("privacy")

RULE = {"zdr": True, "data_collection": "deny"}
# The service's published list of endpoints that keep nothing. It holds no client information.
_LIST_PATH = "/endpoints/zdr"
_FRESH_FOR, _RETRY_AFTER = 3600.0, 60.0
_cache: dict = {"at": 0.0, "rows": None, "tried": 0.0}


class NotPrivate(RuntimeError):
    """The model cannot be used without its provider keeping something."""


def _rows(base_url: str) -> Optional[list]:
    """The list, or None when it cannot be read just now. The service still enforces `zdr`
    on the request itself, so an unreadable list never lets anything through."""
    now = time.time()
    if _cache["rows"] is not None and now - _cache["at"] < _FRESH_FOR:
        return _cache["rows"]
    if now - _cache["tried"] < _RETRY_AFTER:
        return _cache["rows"]
    _cache["tried"] = now
    try:
        with net.client(timeout=10) as client:
            rows = client.get(base_url.rstrip("/") + _LIST_PATH).json()["data"]
        if isinstance(rows, list) and rows:
            _cache.update(rows=rows, at=now)
    except Exception:      # noqa: BLE001
        pass
    return _cache["rows"]


# No model is named on a screen. The name goes to the log, for the supplier.
REFUSAL = ("Nothing was sent: the service chosen for this task has no zero data retention option. "
           "Please tell your supplier.")


def _keeps_for_safety(row: dict) -> bool:
    return bool(row.get("safety_retention"))


def check(base_url: str, model: str) -> list[str]:
    """Before anything is sent: stop if the model is not offered with zero retention.
    Returns the endpoints to leave out because they hold prompts back for safety checks."""
    rows = _rows(base_url)
    if rows is None:
        return []
    mine = [r for r in rows if r.get("model_id") == model]
    if not any(not _keeps_for_safety(r) for r in mine):
        log.warning("no zero data retention endpoint for %s; nothing was sent", model)
        raise NotPrivate(REFUSAL)
    return sorted({r["tag"] for r in mine if _keeps_for_safety(r) and r.get("tag")})


def apply(payload: dict, leave_out: Optional[list[str]] = None) -> dict:
    """The request as it may be sent. The rule wins over anything already there."""
    provider = {**(payload.get("provider") or {}), **RULE}
    if leave_out:
        provider["ignore"] = sorted(set(provider.get("ignore") or []) | set(leave_out))
    return {**payload, "provider": provider}
