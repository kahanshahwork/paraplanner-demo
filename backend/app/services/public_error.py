"""
What a firm may be told when a run fails.

The service's own words can name a model, a company or the routing behind the
product, so they never reach a screen. They still go to the supplier, unchanged, in
telemetry; this is applied only where a message leaves for the browser.
"""
from __future__ import annotations

import re

GENERIC = "The service could not complete this run. Please try again, and tell your supplier if it happens again."
BUSY = "The service is busy. Please try again in a few minutes."
UNAVAILABLE = "The service for this task is not available. Please tell your supplier."
ACCOUNT = "The supplier account needs attention. Please tell your supplier."
TOO_LONG = "These documents are too long to send together. Take some out and try again."
# The model's name stays with the supplier: no screen a firm sees names one.
NOT_PRIVATE = ("Nothing was sent. The service chosen for this task cannot promise to keep none of your "
               "information. Please tell your supplier.")
_PRIVACY = re.compile(r"zero data retention|data policy|\bzdr\b", re.I)

_STATUS = re.compile(r"^\s*(\d{3}):")
# Words that only the service would use. Our own sentences avoid every one of them.
_INSIDE = re.compile(r"openrouter|anthropic|claude|openai|gpt|glm|z-ai|gemini|google|qwen|deepseek|kimi|mistral|bedrock"
                     r"|provider|endpoint|model|token|https?://|Traceback", re.I)


def public_error(raw) -> str:
    text = str(raw or "").strip()
    if not text:
        return text
    if _PRIVACY.search(text):
        return NOT_PRIVATE
    m = _STATUS.match(text)
    if m:
        code = int(m.group(1))
        if code == 413 or re.search(r"context length|prompt is too long|context window", text, re.I):
            return TOO_LONG
        if code in (401, 402, 403):
            return ACCOUNT
        if code == 404:
            return UNAVAILABLE
        if code == 429 or code >= 500:
            return BUSY
        return GENERIC
    if "stayed busy" in text:
        return BUSY
    return GENERIC if _INSIDE.search(text) else text
