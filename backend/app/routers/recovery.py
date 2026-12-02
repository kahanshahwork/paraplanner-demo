"""
Forgotten password and user ID, and the terms of use.

The reset routes are PUBLIC on purpose - the person asking cannot sign in - and
safe because of what each one needs: asking creates a request the SUPPLIER must
approve, and every later step needs the secret only the asking browser holds
(see services/recovery.py). Staff do not use these: their owner or team admin
resets them under Teams & users.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core import security as _security

from app.routers.auth import current_user
from app.services import auth, legal, recovery

recovery_router = APIRouter(prefix="/api", tags=["recovery"])


class _Held(BaseModel):
    request_id: str = Field(max_length=64)
    nonce: str = Field(max_length=128)


class _Complete(_Held):
    user_id: str = Field(max_length=64)
    password: str = Field(max_length=200)


def _guard(fn, *a):
    try:
        return fn(*a)
    except recovery.RecoveryError as exc:
        raise HTTPException(exc.status, exc.message) from exc


@recovery_router.post("/auth/forgot/request")
def forgot_request(request: Request):
    # Three requests an hour from any one OTHER PC, on top of the firm-wide five.
    # Without it, one PC on the network could use up all five every hour and
    # keep the real owner from ever asking. The host PC itself is not counted
    # here, so the owner sitting at it is held only by the firm-wide limit.
    ip = _security.client_ip(request)
    wait = None if _security.is_loopback(ip) else _security.forgot_limiter.hit(ip)
    if wait:
        raise HTTPException(429, "too many reset requests from this computer - "
                                 "please try again later", headers={"Retry-After": str(wait)})
    return _guard(recovery.request_reset)


@recovery_router.post("/auth/forgot/status")
def forgot_status(body: _Held):
    return _guard(recovery.check, body.request_id, body.nonce)


@recovery_router.post("/auth/forgot/complete")
def forgot_complete(body: _Complete):
    return _guard(recovery.complete, body.request_id, body.nonce, body.user_id, body.password)


# ---- the copyright notice and the terms -------------------------------------

@recovery_router.get("/legal/notice")
def legal_notice():
    """What the sign-in page shows before anybody signs in. Public: it is a
    notice, and the terms are shown to everyone who is about to accept them."""
    t = legal.current_terms()
    return {**legal.notice(),
            "terms": {"version": t["version"], "title": t["title"], "text": t["text"]}}


class _Accept(BaseModel):
    version: str = Field(max_length=64)


@recovery_router.post("/legal/accept")
def legal_accept(body: _Accept, user: auth.User = Depends(current_user)):
    try:
        return legal.accept(user, body.version)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
