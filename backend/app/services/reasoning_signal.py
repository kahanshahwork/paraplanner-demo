"""What the browser is told while a model reasons: THAT it is reasoning, never WHAT.

WHY. Extraction, the initial review and the chat (including the SoA draft) used to
forward the model's reasoning text to the screen as it arrived. That text is the
model talking to itself about our instructions -- the kit, the schema, the steps
the app asks for -- and on a firm's screen it shows how ParaIQ works underneath
while telling an adviser nothing they can use. Anyone could also read it in the
browser's network panel even when the screen hid it.

So the text stays on the server (the model router still sees all of it, so loop
detection, token counts and every error message work exactly as before) and the
browser receives only a signal with no text in it: the first one the moment
reasoning starts -- which is what lets a person see the request reached the model
and it is working -- and then at most one a second while it continues, so the
screen can tell "still reasoning" from "gone quiet".

Fewer, smaller messages than before: a reasoning run used to send one message per
chunk with the chunk's text, often several a second.
"""
from __future__ import annotations

import time


class ReasoningSignal:
    """Turns a stream of reasoning chunks into text-free signals, at most one per
    `every` seconds. The first chunk always signals at once."""

    def __init__(self, every: float = 1.0):
        self.every = every
        self._last: float | None = None
        self.chunks = 0

    def due(self) -> bool:
        """Call once per reasoning chunk. True when a signal should be sent now."""
        self.chunks += 1
        now = time.monotonic()
        if self._last is None or now - self._last >= self.every:
            self._last = now
            return True
        return False
