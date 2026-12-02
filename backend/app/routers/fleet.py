"""Two small endpoints the screens use to look after themselves.

  GET  /api/build         the screen build the server holds. Public, no-store: a page
                          too old to be signed in must still be able to ask.
  POST /api/client-error  a screen reports that it broke. Public (the screen that broke
                          may be the sign-in page), rate limited and length limited.
"""
from __future__ import annotations

import time
from collections import deque

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.services import fleet, scrub
from app.version import APP_VERSION

fleet_router = APIRouter(prefix="/api", tags=["fleet"])

_NO_STORE = {"Cache-Control": "no-store, max-age=0"}


@fleet_router.get("/build")
def build():
    return JSONResponse({"server_version": APP_VERSION, "ui_build": fleet.ui_build()},
                        headers=_NO_STORE)


class ClientError(BaseModel):
    message: str = Field("", max_length=600)
    cls: str = Field("Error", max_length=80)
    where: str = Field("", max_length=200)
    ui: str = Field("", max_length=60)


_times: deque = deque(maxlen=30)


@fleet_router.post("/client-error")
def client_error(body: ClientError, request: Request):
    # Ten a minute from any one address, inside the thirty a minute for everyone:
    # a single PC (or a script on one) can no longer fill the log on its own.
    from app.core import security as _security
    if _security.client_error_limiter.hit(_security.client_ip(request)):
        return JSONResponse({"ok": False, "dropped": True}, status_code=429)
    now = time.time()
    if len(_times) >= 30 and now - _times[0] < 60:
        return JSONResponse({"ok": False, "dropped": True}, status_code=429)
    _times.append(now)
    where = scrub.route_label(body.where) or "(screen)"
    text = f"{body.cls}: {body.message}" if body.message else (body.cls or "Error")
    fleet.problem("screen", where, text, ui=fleet.clean_ui_label(body.ui))
    return {"ok": True}
