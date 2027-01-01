"""The passphrase screen's calls. Setting it, opening with it and changing it are done on the
PC that runs ParaIQ, never from another computer on the network."""
from __future__ import annotations

import logging
import threading
import time

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.formparsers import MultiPartParser

from app.core import security
from app.core import settings
from app.routers.auth import COOKIE_NAME, current_user, require_owner
from app.services import cancel
from app.storage import vault

log = logging.getLogger("paraplanner.vault")
router = APIRouter(prefix="/api/lock", tags=["lock"])

# Uploads stay in memory until they are saved locked, not set down readable in a temporary file.
MultiPartParser.spool_max_size = 200 * 1024 * 1024

BOOT_KEYS = ("PP_FIRM", "PP_FIRM_NAME", "PP_HOST", "PP_PORT")


class LockGate:
    """While the lock is closed, nothing under /api answers except the lock itself."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.startswith("/api/") and not path.startswith("/api/lock/"):
                if vault.locked():
                    return await JSONResponse({"detail": "ParaIQ is locked."}, 423)(scope, receive, send)
                vault.seen()
        return await self.app(scope, receive, send)


class Passphrase(BaseModel):
    passphrase: str = Field(max_length=500)


class Recover(Passphrase):
    recovery: str = Field(max_length=100)


class Change(Passphrase):
    new: str = Field(max_length=500)


def _here(request: Request) -> None:
    if not security.is_loopback(security.client_ip(request)):
        raise HTTPException(403, "This is done on the computer that runs ParaIQ.")


def _may_set(token: str) -> None:
    """The first passphrase. With accounts already there, only the signed-in owner sets it;
    on a brand new install there is nobody to sign in as yet."""
    from app.storage import db
    if vault.enabled():
        raise HTTPException(400, "A passphrase is already set.")
    if db.has_any_user() and not require_owner(current_user(token)):
        raise HTTPException(403, "only the firm owner can do this")


def _busy() -> bool:
    with cancel._lock:
        return bool(cancel._runs)


def _try(fn):
    try:
        return fn()
    except vault.LockError as e:
        time.sleep(1)                              # slow down guessing
        raise HTTPException(400, str(e))


@router.get("/status")
def status(request: Request):
    here = security.is_loopback(security.client_ip(request))
    on = vault.enabled()
    return {"set": on, "locked": vault.locked(), "here": here}


@router.get("/old-copy")
def old_copy(request: Request, user=Depends(require_owner)):
    """Where the readable copy made before the first passphrase is, while it still exists."""
    _here(request)
    return {"path": "  and  ".join(str(p) for p in vault.old_copies()) if vault.enabled() else ""}


@router.post("/setup")
def setup(body: Passphrase, request: Request,
          token: str = Cookie(default="", alias=COOKIE_NAME)):
    _here(request)
    _may_set(token)
    if _busy():
        raise HTTPException(409, "Something is still running. Wait for it to finish, then try again.")
    boot = {k: settings.get(k) for k in BOOT_KEYS if settings.get(k) not in (None, "")}
    try:
        return {"recovery": _try(lambda: vault.setup(body.passphrase, boot))}
    except HTTPException:
        raise
    except Exception as e:                         # noqa: BLE001
        log.exception("locking the data folder")
        raise HTTPException(500, f"Locking didn't finish ({type(e).__name__}: {str(e)[-300:]}). Nothing is lost: a "
                                 f"copy from before is in {vault.OLD_COPY}. Unlock with your passphrase to carry on, "
                                 "then make a new recovery key in Settings.")


@router.post("/unlock")
def unlock(body: Passphrase, request: Request):
    _here(request)
    _try(lambda: vault.unlock(body.passphrase))
    return {}


@router.post("/recover")
def recover(body: Recover, request: Request):
    _here(request)
    _try(lambda: vault.recover(body.recovery, body.passphrase))
    return {}


@router.post("/lock")
def lock_now(request: Request, user=Depends(current_user)):
    _here(request)
    if _busy():
        raise HTTPException(409, "Something is still running. Stop it or wait for it, then lock.")
    vault.lock()
    return {}


@router.post("/change")
def change(body: Change, request: Request, user=Depends(require_owner)):
    _here(request)

    def go():
        lock = vault.lock_file()
        lock.set_passphrase(lock.open(body.passphrase), body.new)
    _try(go)
    return {}


@router.post("/new-recovery")
def new_recovery(body: Passphrase, request: Request, user=Depends(require_owner)):
    _here(request)

    def go():
        lock = vault.lock_file()
        return lock.new_recovery(lock.open(body.passphrase))
    return {"recovery": _try(go)}


@router.delete("/old-copy")
def delete_old_copy(request: Request, user=Depends(require_owner)):
    _here(request)
    if vault.locked():
        raise HTTPException(423, "ParaIQ is locked.")
    vault.delete_old_copy()
    return {}


@router.on_event("startup")
def _lock_when_idle():
    def loop():
        stop = threading.Event()
        while not stop.wait(60):
            if vault.enabled() and not vault.locked() and vault.idle_for() > vault.IDLE_SECONDS and not _busy():
                vault.lock()

    threading.Thread(target=loop, name="idle-lock", daemon=True).start()
