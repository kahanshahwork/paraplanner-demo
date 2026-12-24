"""
Pets: the settings page's view, and the feed the desktop overlay reads.

THREE DOORS, THREE KINDS OF CALLER
  GET  /api/pets/state    a signed-in person: the settings, whether the overlay is
                          running, and (from this PC) the pets that exist now.
  PUT  /api/pets/prefs    a signed-in person, FROM THIS PC ONLY. The overlay is
                          drawn on this PC's screen, so a colleague on another PC
                          does not get to switch it off or change its size.
  GET  /api/pets/feed     the overlay process only (and POST /feed/off, its
                          "Turn pets off" menu item). It has no session, so it
                          proves itself with a random token the launcher made at
                          start-up and passed to it privately, and it must
                          connect from this PC (loopback). A request from the
                          office network is refused even with the token.

NOTHING HERE IS SENT ANYWHERE. Names stay on this PC: the feed is loopback-only
and the pet list is held in memory.
"""
from __future__ import annotations

import hmac
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.routers.auth import current_user
from app.services import activity, fleet, pets_prefs

pets_router = APIRouter(prefix="/api/pets", tags=["pets"])
log = logging.getLogger("paraplanner.pets")

TOKEN_ENV = "PARAIQ_OVERLAY_TOKEN"
TOKEN_HEADER = "X-Overlay-Token"
SEEN_FRESH_SECONDS = 10                      # the overlay polls about once a second

_overlay_seen = {"at": 0.0}
_click = {"id": 0, "page": "", "at": 0.0}
_page_seen = {"at": 0.0}
CLICK_FRESH_SECONDS = 30
PAGE_FRESH_SECONDS = 15


def overlay_token() -> str:
    return os.environ.get(TOKEN_ENV, "")


def _overlay_running() -> bool:
    return time.time() - _overlay_seen["at"] < SEEN_FRESH_SECONDS


def _windows() -> bool:
    return os.name == "nt"


_supervisor = None


def _start_overlay(request: Request) -> None:
    """The installed app's tray program starts the desktop pets. Run any other way (a
    terminal, a browser only) nothing did, so the app starts them itself, the first
    time a page on this PC asks."""
    global _supervisor
    if _supervisor or overlay_token() or not _windows() or not activity.request_is_local(request):
        return
    port = (request.scope.get("server") or (None, None))[1]
    if not port:
        return
    try:
        from app.overlay import supervisor
        os.environ[TOKEN_ENV] = secrets.token_urlsafe(32)
        _supervisor = supervisor.Supervisor(lambda: pets_prefs.load()["enabled"],
                                            supervisor.spawn_real(port, Path(__file__).resolve().parents[2]))
        _supervisor.start_thread()
    except Exception:                                          # noqa: BLE001 - pets never stop the app
        log.warning("the desktop pets could not be started", exc_info=True)


class PrefsIn(BaseModel):
    enabled: Optional[bool] = None
    size: Optional[str] = None
    hide_names: Optional[bool] = None


@pets_router.get("/state")
def state(request: Request, user=Depends(current_user)):
    here = activity.request_is_local(request)
    prefs = pets_prefs.load()
    return {
        "prefs": prefs,
        # Only from this PC: from anywhere else the settings are read-only and
        # the list is empty (it is this PC's screen they would appear on).
        "this_pc": here,
        "overlay_supported": _windows(),
        "overlay_running": _overlay_running(),
        "pets": activity.snapshot(local_only=True, hide_names=prefs["hide_names"]) if here else [],
    }


@pets_router.put("/prefs")
def put_prefs(body: PrefsIn, request: Request, user=Depends(current_user)):
    if not activity.request_is_local(request):
        raise HTTPException(403, "The desktop pets are shown on the PC where ParaIQ is installed, "
                                 "so they can only be changed from that PC.")
    if body.size is not None and body.size not in pets_prefs.SIZES:
        raise HTTPException(400, "size must be small, medium or large")
    return {"prefs": pets_prefs.save(body.model_dump(exclude_none=True))}


def _overlay_only(request: Request) -> None:
    token = overlay_token()
    host = request.client.host if request.client else ""
    # 404, not 401/403: with no token configured (ParaIQ started some other way) or
    # a wrong one, this door should look like it is not there.
    given = request.headers.get(TOKEN_HEADER, "")
    if not token or not fleet.is_local(host) or not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(404, "not found")


@pets_router.post("/feed/off")
def feed_off(request: Request):
    """The overlay's right-click menu: 'Turn pets off'. The same switch as in Settings."""
    _overlay_only(request)
    return {"prefs": pets_prefs.save({"enabled": False})}


class ClickIn(BaseModel):
    page: str = ""


@pets_router.post("/click")
def pet_clicked(body: ClickIn, request: Request):
    """The overlay says a pet was clicked. Returns whether a page of the app is open
    and listening, so the overlay knows if a new tab is needed at all."""
    _overlay_only(request)
    page = body.page if body.page.startswith("/") and not body.page.startswith("//") else "/"
    _click.update(id=_click["id"] + 1, page=page[:200], at=time.time())
    return {"live": time.time() - _page_seen["at"] < PAGE_FRESH_SECONDS}


@pets_router.get("/click")
def pet_click_poll(request: Request, since: int = -1, user=Depends(current_user)):
    """An open page asks whether a pet was clicked since it last looked. The first
    answer (since < 0) only sets its baseline."""
    _start_overlay(request)
    if not activity.request_is_local(request):
        return {"id": _click["id"], "page": ""}
    _page_seen["at"] = time.time()
    fresh = time.time() - _click["at"] < CLICK_FRESH_SECONDS
    if since >= 0 and _click["id"] > since and fresh:
        return {"id": _click["id"], "page": _click["page"]}
    return {"id": _click["id"], "page": ""}


@pets_router.get("/feed")
def feed(request: Request):
    _overlay_only(request)
    _overlay_seen["at"] = time.time()
    prefs = pets_prefs.load()
    return {
        "enabled": prefs["enabled"],
        "size": prefs["size"],
        "pets": activity.snapshot(local_only=True, hide_names=prefs["hide_names"]) if prefs["enabled"] else [],
    }
