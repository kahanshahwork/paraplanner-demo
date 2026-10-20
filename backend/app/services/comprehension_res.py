"""
The comprehension kit — the shipment that governs the document-comprehension
call. It ships WHOLE and IN ORDER (identity -> guards -> output-spec), then the
rendered documents follow, then nothing.

This kit is fact-free and holds NO advice knowledge. It must never be combined
with the SoA kit (the two kits meet only at the CCM).

NO DOCTRINE PREFIX. The no-hardcoding doctrine is a standard for BUILDING a
knowledge base — the discipline an author works under while writing kits. It is
not instruction for a comprehension run. Prepending it spent thousands of
tokens telling the model how to audit files it is not being asked to audit, and
framed a document-reading job as a kit-authoring one.

SOURCED FROM THE KIT API. The ordering above is applied SERVER-SIDE and arrives
assembled; nothing here joins or re-orders anything. That is not a detail — the
assembled text is the cached prompt prefix, and a local assembly step that
drifted from the server's by one byte would cost a cache miss on every call
without changing a single answer, so nobody would ever notice.
"""
from functools import lru_cache

from app.services.res_client import fetch_res, res_meta

RES_NAME = "comprehension"


@lru_cache(maxsize=1)
def comprehension_system_prompt() -> str:
    """The full kit as one system prompt.

    lru_cache on top of the client's own cache is deliberate: it guarantees the
    SAME string object for the life of the process, so the prompt prefix cannot
    vary between two calls even in principle.
    """
    return fetch_res(RES_NAME)


def res_info() -> dict:
    """Non-sensitive summary for health and debug — never returns kit content."""
    text = comprehension_system_prompt()
    meta = res_meta(RES_NAME)
    return {
        "resource": RES_NAME,
        "version": meta.get("version"),
        "chars": len(text),
        "approx_tokens": len(text) // 4,
    }
