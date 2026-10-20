"""
A firm owner who has forgotten their password, without asking them to run anything.

WHY IT IS SHAPED LIKE THIS
Passwords are stored one-way, so nobody - including us - can say what one was.
Recovery is therefore a RESET, and a reset needs somebody to say "yes, this is
the owner". For staff that somebody is the owner or a team admin, inside the
app. An owner has nobody above them, so the somebody is the supplier:

  1. On the sign-in page the owner presses "Forgot password".
  2. This install asks the control plane for a reset. It comes back with a
     four-digit number, shown on screen. The owner phones the supplier and reads
     it out.
  3. The supplier sees the request in the admin panel, checks the number and the
     firm, and approves it. Nothing is typed by the firm.
  4. The owner's screen, which has been waiting, now lets them choose a new
     password for their account. The page also shows their user ID, so a
     forgotten user ID is recovered in the same step.

WHAT KEEPS IT SAFE
  * An approval is only useful to the browser that asked. At step 2 this install
    makes up a long random secret, hands it to that browser, and keeps only its
    hash. Completing a reset needs that secret AND the supplier's approval, so a
    stranger who simply opens the sign-in page later cannot use somebody else's
    approval.
  * An approval lasts 30 minutes, works once, and is cancelled by any newer
    request. Five requests an hour at most, on both ends.
  * Only OWNER accounts can be reset this way. Staff are reset by their owner.
  * The Worker never sees a password. It only says yes or no to a request this
    install made.
  * Every completed reset is recorded as a change (who, not what) and ends every
    open session of that account.

The supplier is the weak point by design: approving without checking who is on
the phone defeats the lot. The admin panel shows the firm, the PC's name and the
number so the check is quick.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import platform
import secrets
from datetime import datetime, timedelta, timezone

from app.services import auth
from app.storage import db

log = logging.getLogger("paraplanner.recovery")

TTL_MINUTES = 30
MAX_PER_HOUR = 5


class RecoveryError(Exception):
    """A refusal with the HTTP status the router should use."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _hash(nonce: str) -> str:
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _control(path: str, body: dict):
    from app.services import telemetry
    if not telemetry.enabled():
        raise RecoveryError(503, "This installation is not connected to ParaIQ support, "
                                 "so it cannot ask for a reset. Please phone your supplier.")
    try:
        return telemetry.control_post(path, body, timeout=15)
    except RecoveryError:
        raise
    except Exception as exc:                                   # noqa: BLE001
        log.info("reset: control plane not reachable (%s)", exc)
        raise RecoveryError(503, "Could not reach ParaIQ support. Check this PC's "
                                 "internet connection and try again.") from exc


def _row(request_id: str, nonce: str):
    """The local request, only if this browser holds its secret."""
    row = db.conn().execute("SELECT * FROM password_resets WHERE request_id = ?",
                            (str(request_id or ""),)).fetchone()
    # compare_digest on the hash, and the same answer for "no such request" and
    # "wrong secret": nobody learns which request ids exist.
    given = _hash(str(nonce or ""))
    if row is None or not hmac.compare_digest(given, row["nonce_hash"]):
        raise RecoveryError(404, "this reset request was not found - start again")
    return row


def request_reset() -> dict:
    """Step 2: ask the supplier. Returns what the browser must hold on to."""
    if not db.has_any_user():
        raise RecoveryError(409, "there is no account to reset yet")
    if not auth.list_owners():
        raise RecoveryError(409, "there is no active owner account on this installation")

    since = (_now() - timedelta(hours=1)).isoformat()
    n = db.conn().execute("SELECT COUNT(*) AS n FROM password_resets WHERE created_at > ?",
                          (since,)).fetchone()["n"]
    if n >= MAX_PER_HOUR:
        raise RecoveryError(429, "too many reset requests - please try again in an hour")

    status, body = _control("/v1/reset/request", {"hostname": platform.node()[:80]})
    if status == 429:
        raise RecoveryError(429, "too many reset requests - please try again in an hour")
    if status != 200 or not body.get("id"):
        raise RecoveryError(502, "ParaIQ support could not take the request just now - "
                                 "please try again in a minute")
    nonce = secrets.token_urlsafe(32)
    with db.tx() as c:
        c.execute("INSERT INTO password_resets (request_id, nonce_hash, code, created_at,"
                  " expires_at) VALUES (?,?,?,?,?)",
                  (body["id"], _hash(nonce), str(body.get("code") or ""),
                   _now().isoformat(), str(body.get("expires_at") or "")))
    return {"request_id": body["id"], "nonce": nonce, "code": body.get("code"),
            "expires_at": body.get("expires_at"), "minutes": TTL_MINUTES}


def check(request_id: str, nonce: str) -> dict:
    """Step 3, from the owner's side: has the supplier decided yet?"""
    row = _row(request_id, nonce)
    if row["used_at"]:
        return {"status": "used"}
    status, body = _control("/v1/reset/status", {"id": row["request_id"]})
    if status != 200:
        raise RecoveryError(502, "ParaIQ support could not be asked just now")
    st = str(body.get("status") or "unknown")
    out = {"status": st, "code": row["code"]}
    if st == "approved":
        # Shown only now, to the browser that holds the secret, and only once the
        # supplier has approved: this is the "forgotten user ID" answer.
        out["owners"] = auth.list_owners()
    return out


def complete(request_id: str, nonce: str, user_id: str, password: str) -> dict:
    """Step 4: choose the new password."""
    row = _row(request_id, nonce)
    if row["used_at"]:
        raise RecoveryError(409, "this reset has already been used")
    status, body = _control("/v1/reset/status", {"id": row["request_id"]})
    if status != 200 or body.get("status") != "approved":
        raise RecoveryError(403, "the supplier has not approved this reset (or it has expired)")
    target = auth.get_user(user_id)
    if target is None or target.role != "owner" or target.status != "active":
        raise RecoveryError(403, "only an owner account can be reset this way")
    try:
        auth.set_password(target.user_id, password, must_change=False)
    except ValueError as exc:
        raise RecoveryError(400, str(exc)) from exc
    with db.tx() as c:
        c.execute("UPDATE password_resets SET used_at = ? WHERE request_id = ?",
                  (_now().isoformat(), row["request_id"]))
    try:
        _control("/v1/reset/used", {"id": row["request_id"]})
    except Exception:                                          # noqa: BLE001
        pass            # the local row already blocks reuse; the Worker's expires anyway
    try:
        from app.services import fleet
        fleet.record_ops("password.reset", team_id=target.team_id, user_id=target.user_id,
                         role=target.role, detail={"what": "supplier"})
    except Exception:                                          # noqa: BLE001
        pass
    return {"ok": True, "username": target.username}
