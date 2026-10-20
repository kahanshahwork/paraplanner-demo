"""
Two small endpoints the screens use to look after themselves.

  GET  /api/build         what screen build and reload-epoch the server holds.
                          Public, no-store, no secrets: a page that is too old to
                          be signed in must still be able to ask.
  POST /api/client-error  a screen reports that it broke. Public, because the
                          screen that broke may be the sign-in page. Rate
                          limited, length limited, and scrubbed.
"""
from __future__ import annotations

import time
from collections import deque

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.services import fleet, scrub
from app.version import APP_VERSION

fleet_router = APIRouter(prefix="/api", tags=["fleet"])

_NO_STORE = {"Cache-Control": "no-store, max-age=0"}


@fleet_router.get("/build")
def build():
    return JSONResponse({"server_version": APP_VERSION,
                         "ui_build": fleet.ui_build(),
                         "ui_epoch": fleet.ui_epoch()}, headers=_NO_STORE)


class ClientError(BaseModel):
    message: str = Field("", max_length=600)
    cls: str = Field("Error", max_length=80)
    where: str = Field("", max_length=200)      # a route or a component name
    ui: str = Field("", max_length=60)


_times: deque = deque(maxlen=30)


@fleet_router.post("/client-error")
def client_error(body: ClientError):
    now = time.time()
    if len(_times) >= 30 and now - _times[0] < 60:
        return JSONResponse({"ok": False, "dropped": True}, status_code=429)
    _times.append(now)
    where = scrub.route_label(body.where) or "(screen)"
    fleet.record_error("ui", where, body.cls or "Error", body.message,
                       ui=fleet.clean_ui_label(body.ui))
    return {"ok": True}
