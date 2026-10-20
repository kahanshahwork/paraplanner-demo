"""
Loads the SoA knowledge kit — the six shipment files that govern the SoA
reasoning call. They ship WHOLE and IN ORDER (identity → knowledge → obligations
→ craft → output_spec → review), as the stable cached system prefix. The CCM and
the adviser instruction follow, in that order; nothing variable precedes the kit,
so the kit prefix caches across turns.

The kit lives server-side and is NEVER returned to any client (IP protection,
handoff §2). This mirrors comprehension_res.py for the front-half; the two kits
are entirely separate and must never be combined — they meet only at the CCM.

There is one shipment shape: six files, one per layer. The three-file shape
(think/know/conform) was retired in v8.3.0 — it was a second packaging of the
same knowledge, selectable by env var, which meant the kit actually loaded could
differ per machine with nothing in the response saying so.
"""
from functools import lru_cache

from app.services.res_client import fetch_res, res_meta

RES_NAME = "soa"


@lru_cache(maxsize=1)
def soa_system_prompt() -> str:
    """The assembled SoA kit as one system prompt.

    ~175k tokens, so this is the kit where prompt caching actually matters
    financially. It arrives pre-assembled and is never rebuilt locally, which
    is what keeps the prefix byte-stable across calls and across restarts.
    """
    return fetch_res(RES_NAME)


def res_info() -> dict:
    """Non-sensitive summary for health/debug — never returns kit content."""
    text = soa_system_prompt()
    meta = res_meta(RES_NAME)
    return {
        "resource": RES_NAME,
        "version": meta.get("version"),
        "files": meta.get("files", []),
        "chars": len(text),
        "approx_tokens": len(text) // 4,
    }
