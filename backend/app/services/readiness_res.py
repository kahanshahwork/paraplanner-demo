"""
The READINESS kit — the pass-B shipment of the comprehension stage.

Identity+craft, guards, the generated requirement_index.json, and the output
spec. The index is the only advice-adjacent content this pass ever sees, and it
holds requirement LISTS only — no strategy reasoning, no craft, no rules
values.

Order is load-bearing: identity first (it governs how everything else is read),
guards second, the index third (the material the review runs against), output
spec last (the target shape). That ordering and the JSON banner around the index
are applied server-side and arrive assembled.

NO DOCTRINE PREFIX. The no-hardcoding doctrine is a standard for BUILDING a
knowledge base, not instruction for a run. This pass USES the knowledge base; it
does not author it. Prepending it cost ~3,500 tokens on every call telling the
model how to audit files it was not being asked to audit.

This kit is entirely separate from the comprehension kit (pass A) and from the
SoA kit. Pass A must NEVER receive this content — that separation is what keeps
the comprehension model free of advice knowledge.
"""
from functools import lru_cache

from app.services.res_client import fetch_res, res_meta

RES_NAME = "readiness"


@lru_cache(maxsize=1)
def readiness_system_prompt() -> str:
    """The assembled kit as one system prompt, identical on every call."""
    return fetch_res(RES_NAME)


def res_info() -> dict:
    """Non-sensitive summary for health/debug — never returns kit content.

    `files` is kept in the shape callers already expect: _shipment_check puts it
    straight into the preflight it shows the paraplanner. The server now owns
    the file list, so it reports what it actually assembled rather than a
    hard-coded guess that could drift from it.
    """
    text = readiness_system_prompt()
    meta = res_meta(RES_NAME)
    return {
        "resource": RES_NAME,
        "version": meta.get("version"),
        "files": meta.get("files", []),
        "chars": len(text),
        "approx_tokens": len(text) // 4,
    }
