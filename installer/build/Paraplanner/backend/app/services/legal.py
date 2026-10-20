"""
The copyright notice and the terms of use.

TWO DIFFERENT THINGS, ON PURPOSE
  * The COPYRIGHT NOTICE is fixed in the build. It says what ParaIQ is and what
    nobody may do to it, and it is shown before anyone signs in, in Settings, in
    the installer and in the footer. The wording lives in legal_text.py.
  * The TERMS OF USE are the supplier's to change as the product changes, with
    no new setup file. They are edited in the admin panel, kept on the Worker,
    and fetched by each install. A copy ships inside the app (legal/terms.md)
    and is used only until the live text has been fetched, or if it never can be.

HOW A CHANGE REACHES A PC
Every reply from the control plane already carries the current terms VERSION.
When it differs from what this PC holds, the new text is fetched once, in the
background, and kept in a small file. So a change costs one extra request per
install, once, and none while nothing changes.

ACCEPTANCE
One row per person per version. A new version (the supplier's choice, not
automatic for typo fixes) asks everybody again at their next sign-in. Each
acceptance is also reported (who, as an anonymous id, and which version) so the
supplier can see who has and has not accepted.

IT MUST NEVER STOP THE APP
Reading the terms, fetching them and recording acceptance swallow their own
errors and fall back to the bundled text. A firm is never locked out because the
Worker was unreachable when a version changed.
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Optional

from app.core.config import DATA_ROOT
from app.storage import db

log = logging.getLogger("paraplanner.legal")

from app.legal_text import (  # noqa: F401  (re-exported: the rest of the app uses these)
    BUNDLED_VERSION, COPYRIGHT_HOLDER, FIRST_YEAR, NOTICE_BODY, NOTICE_HEADLINE,
    NOTICE_SHORT, PRODUCT, bundled_terms_raw, copyright_line, notice, notice_text, terms_plain)

_CACHE_FILE = DATA_ROOT / "terms_cache.json"


# --------------------------------------------------------------------------- #
# The text of the terms: supplier's copy if we have one, else the bundled one
# --------------------------------------------------------------------------- #

def bundled_terms() -> dict:
    text = bundled_terms_raw()
    title, _, body = text.partition("\n")
    return {"version": BUNDLED_VERSION, "title": title.strip() or "Terms of use",
            "text": body.strip() or text.strip(), "source": "bundled"}


def _read_cache() -> Optional[dict]:
    try:
        d = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        if d.get("version") and d.get("text"):
            return {"version": str(d["version"]), "title": str(d.get("title") or "Terms of use"),
                    "text": str(d["text"]), "source": "supplier"}
    except Exception:                                          # noqa: BLE001
        pass
    return None


def current_terms() -> dict:
    """The terms in force on this PC right now."""
    return _read_cache() or bundled_terms()


def _write_cache(d: dict) -> None:
    _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": d["version"], "title": d["title"],
                               "text": d["text"]}), encoding="utf-8")
    tmp.replace(_CACHE_FILE)


_fetching = threading.Lock()


def sync_from_supplier() -> bool:
    """Fetch the supplier's terms and keep them. True when they changed."""
    if not _fetching.acquire(blocking=False):
        return False
    try:
        from app.services import telemetry
        if not telemetry.enabled():
            return False
        status, body = telemetry.control_post("/v1/terms", {}, timeout=15)
        if status != 200 or not isinstance(body, dict):
            return False
        version = str(body.get("version") or "")
        text = str(body.get("text") or "").strip()
        if not version or not text:
            return False
        have = _read_cache()
        if have and have["version"] == version and have["text"] == text:
            return False
        _write_cache({"version": version, "title": str(body.get("title") or "Terms of use"),
                      "text": text})
        return True
    except Exception as exc:                                   # noqa: BLE001
        log.debug("terms not fetched (%s)", exc)
        return False
    finally:
        _fetching.release()


def note_remote_version(version) -> None:
    """A control-plane reply said which terms version is current. Fetch if new."""
    try:
        v = str(version or "")
        if not v:
            return
        have = _read_cache()
        if have and have["version"] == v:
            return
        threading.Thread(target=sync_from_supplier, name="terms-sync", daemon=True).start()
    except Exception:                                          # noqa: BLE001
        pass


# --------------------------------------------------------------------------- #
# Acceptance
# --------------------------------------------------------------------------- #

def has_accepted(user_id: str, version: Optional[str] = None) -> bool:
    version = version or current_terms()["version"]
    row = db.conn().execute(
        "SELECT 1 FROM terms_acceptance WHERE user_id = ? AND version = ?",
        (user_id, version)).fetchone()
    return row is not None


def status_for(user_id: str) -> dict:
    t = current_terms()
    try:
        accepted = has_accepted(user_id, t["version"])
    except Exception:                                          # noqa: BLE001
        accepted = True        # a failure to read must never lock a firm out
    return {"version": t["version"], "title": t["title"], "accepted": accepted}


def accept(user, version: str) -> dict:
    """Record that `user` accepted `version`, which must be the one in force."""
    t = current_terms()
    if str(version) != t["version"]:
        raise ValueError("these terms have just changed - please read the new text")
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO terms_acceptance (user_id, version, accepted_at)"
                  " VALUES (?,?,?)", (user.user_id, t["version"], db.now_iso()))
    try:
        from app.services import fleet
        fleet.record_ops("terms.accepted", team_id=user.team_id, user_id=user.user_id,
                         role=user.role, detail={"v": t["version"]})
    except Exception:                                          # noqa: BLE001
        pass
    return {"version": t["version"], "accepted": True}
