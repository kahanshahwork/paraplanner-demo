"""
The activation API.

TWO ENDPOINTS, AND ONE AWKWARD QUESTION ABOUT WHO MAY CALL THEM.

A blank installation has no accounts, so there is nobody to authenticate. The
activation screen is therefore the one place in this app that must work with no
session — it is what comes BEFORE the first account exists. That is not a hole
so long as the rule is stated exactly:

  * BEFORE ACTIVATION: anyone reaching the app may activate it. On a machine
    that has just been installed, that is the person installing it, and
    requiring an account first would be a locked door with the key inside.
  * AFTER ACTIVATION: owner only. Re-activating is how a firm is moved to a new
    licence or a new control plane, and it rewrites the model key — an
    ordinary member must not be able to do it, and neither must a visitor on
    the office LAN.

The licence key is itself the credential. Without a valid one this endpoint
gives out nothing at all: the control plane refuses, and an unapproved machine
gets a firm name and no configuration.
"""
from __future__ import annotations

from fastapi import APIRouter, Cookie, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Optional

from app.core import security as _security
from app.services import activation, auth
from app.routers.auth import COOKIE_NAME

activation_router = APIRouter(prefix="/api/activation", tags=["activation"])


class ActivateBody(BaseModel):
    licence_key: str = Field(max_length=4096)
    # The manual escape hatch, and the reason it exists: if a control plane
    # moves and an install misses the heartbeat that would have moved it, its
    # key still carries the OLD address and it has no way back. An owner can
    # then be told an address over the phone. Blank means "read it from the
    # key", which is the normal case and what the screen submits.
    control_url: Optional[str] = Field(None, max_length=500)


@activation_router.get("/state")
def get_state():
    """Whether this installation is licensed, and to whom.

    Unauthenticated, deliberately, and carries no secret. The sign-in screen
    reads it before anyone has signed in — that is the whole point of it.
    """
    return activation.state()


@activation_router.post("")
def activate(body: ActivateBody, request: Request,
             pp_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME)):
    """Exchange a licence key for this firm's configuration.

    Never raises for a rejected licence: a wrong key comes back as ok=false
    with a sentence explaining it. A 4xx here would be shown to the person as a
    browser error, and this screen has no other content to fall back on.
    """
    # Twenty tries an hour from one address: far more than a person mistyping a
    # key ever needs, and it stops a script from hammering the licence service
    # through this PC.
    wait = _security.activation_limiter.hit(_security.client_ip(request))
    if wait:
        raise HTTPException(429, "too many activation attempts from this computer - "
                                 "please wait a while and try again",
                            headers={"Retry-After": str(wait)})
    if activation.is_activated():
        # Already licensed, so this is a change rather than a first setup, and
        # the ordinary rule applies again: owner only.
        user = auth.user_for_token(pp_session or "")
        if user is None or not user.is_owner:
            raise HTTPException(
                403, "this installation is already activated — sign in as the "
                     "owner to change its licence")
    return activation.activate(body.licence_key, body.control_url)
