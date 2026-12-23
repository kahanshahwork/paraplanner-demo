"""
Loads the two compliance kits: the review kit and the compliance chat kit.

Both arrive from the Worker already assembled, exactly as the SoA kit does, and
are never rebuilt locally, so the prompt prefix is byte-stable across calls and
restarts (see res_client.py). They are separate shipments that share one law
register; they are never combined. A kit is never returned to a browser and never
shown to an adviser, an auditor or a client (standing rule).

Callers go through run_gateway, not through this module, so that where the kit
text lives (here on the host, or behind a supplier-side run service) can be
decided in one place.
"""
from functools import lru_cache

from app.services.res_client import fetch_res, res_meta

REVIEW_RES = "compliance"
CHAT_RES = "compliance_chat"


@lru_cache(maxsize=1)
def review_system_prompt() -> str:
    return fetch_res(REVIEW_RES)


@lru_cache(maxsize=1)
def chat_system_prompt() -> str:
    return fetch_res(CHAT_RES)


def clear_memo() -> None:
    review_system_prompt.cache_clear()
    chat_system_prompt.cache_clear()


def res_info(name: str) -> dict:
    """Non-sensitive summary for health/debug/audit stamping. Never kit content."""
    text = fetch_res(name)
    meta = res_meta(name)
    return {"resource": name, "version": meta.get("version"), "sha256": meta.get("sha256"),
            "chars": len(text), "approx_tokens": len(text) // 4}
