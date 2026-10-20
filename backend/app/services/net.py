"""Every outgoing web request from the program goes through here.

One thing is decided here: which certificates are trusted. On Windows the program
trusts the same certificates the PC's browsers trust, so a company network that
re-signs web traffic with its own certificate (installed on the PC by its IT
people) does not stop the program from reaching the model service. Where that is
not available the built-in list of public certificates is used, as before.
"""
from __future__ import annotations

import logging
import platform
import ssl
from typing import Any

import httpx

log = logging.getLogger("paraplanner.net")

_ctx: Any = None
_source = ""


def verify() -> Any:
    """The `verify` argument for httpx: a Windows-store context, or True."""
    global _ctx, _source
    if _ctx is not None:
        return _ctx
    _ctx = True
    _source = "bundled"
    if platform.system() == "Windows":
        try:
            import truststore
            _ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            _source = "windows"
        except Exception as exc:                               # noqa: BLE001
            log.warning("Windows certificate store not available (%s); "
                        "using the bundled list", exc)
            _ctx, _source = True, "bundled"
    return _ctx


def certs() -> str:
    verify()
    return _source


def _with_verify(kw: dict) -> dict:
    v = verify()
    if v is not True:
        kw.setdefault("verify", v)
    return kw


def client(**kw) -> httpx.Client:
    return httpx.Client(**_with_verify(kw))


def post(url: str, **kw) -> httpx.Response:
    return httpx.post(url, **_with_verify(kw))


def get(url: str, **kw) -> httpx.Response:
    return httpx.get(url, **_with_verify(kw))
