"""
The single place that decides where a run's kit text comes from.

WHY THIS FILE EXISTS
Every review, chat and draft needs a kit, and today the kit is fetched from the
Worker and held on the firm's host PC for the run ("direct"). Whether that stays so
is an open decision (the kit is the supplier's IP, and anything that reaches a
machine the supplier does not control can be read by whoever administers it). The
alternative is a supplier-side run service that receives the document, adds the kit
there and returns the result, so the host never holds the kit or the model key. That
changes who sees client documents, so it is the owner's decision, not a code detail.

So no caller asks a kit module for text directly. They ask here, by purpose, and
the answer can change in this one file without touching a router. Only "direct"
exists today; "service" is refused with a plain message rather than half-working.

Never returns anything to a browser. `stamp()` returns the facts that belong in an
audit trail (which resource, which version, its checksum) and never any text.
"""
from __future__ import annotations

import os
from typing import Callable

from app.services import compliance_res
from app.services.res_client import res_meta
from app.services.roa_res import roa_system_prompt
from app.services.soa_res import soa_system_prompt

DIRECT = "direct"
SERVICE = "service"


class RunModeUnavailable(RuntimeError):
    """The configured run mode is not built. Said in words to act on."""


def run_mode() -> str:
    return (os.environ.get("PP_RUN_MODE") or DIRECT).strip().lower()


# purpose -> (resource name, function giving its text). Purposes are what the
# caller is DOING; resource names are what the supplier publishes.
_PURPOSES: dict[str, tuple[str, Callable[[], str]]] = {
    "soa": ("soa", soa_system_prompt),
    "roa": ("roa", roa_system_prompt),
    "compliance_review": (compliance_res.REVIEW_RES, compliance_res.review_system_prompt),
    "compliance_chat": (compliance_res.CHAT_RES, compliance_res.chat_system_prompt),
}


def purposes() -> tuple[str, ...]:
    return tuple(_PURPOSES)


def system_prompt(purpose: str) -> str:
    """The kit text for this purpose, for the system role of one model call."""
    if purpose not in _PURPOSES:
        raise KeyError(f"no resource for purpose '{purpose}'")
    mode = run_mode()
    if mode != DIRECT:
        raise RunModeUnavailable(
            f"run mode '{mode}' is not available in this build; only '{DIRECT}' is. "
            f"Clear PP_RUN_MODE to use the default.")
    return _PURPOSES[purpose][1]()


def stamp(purpose: str) -> dict:
    """Which kit produced a result: resource, version, checksum. Never any text."""
    if purpose not in _PURPOSES:
        raise KeyError(f"no resource for purpose '{purpose}'")
    meta = res_meta(_PURPOSES[purpose][0])
    return {"resource": meta.get("resource"), "version": meta.get("version"),
            "sha256": meta.get("sha256"), "chars": meta.get("chars")}
