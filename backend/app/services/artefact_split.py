"""
artefact_split.py — splits one model stream into three artefacts, AS IT STREAMS.

WHAT THE MODEL EMITS

    <the client's document>
    ===ISSUE_SUMMARY===
    <everything the adviser must resolve>
    ===TRACE===
    <a JSON record of what was written and what it rests on>

WHY THIS IS A STREAMING SPLITTER AND NOT A PARSER

The obvious implementation collects the whole reply, splits on the markers, and returns
three strings. It is also wrong here, for one reason: the chat pane is fed from the token
stream. Collect-then-split means either the chat shows nothing until generation finishes —
losing the thing that makes a chat feel alive — or it shows everything, including the
separator tokens and the raw JSON trace scrolling past the reader.

So the split happens on the wire. Only the first artefact is forwarded to chat. The moment
a separator is recognised, forwarding stops and the rest is captured silently. What the
person watching sees is exactly what they saw before this feature existed: the document,
and nothing else.

THE PART THAT IS EASY TO GET WRONG

A separator does not arrive whole. Tokens are chunked arbitrarily, so `===TRACE===` can
land as `==`, `=TRA`, `CE=`, `==`. A naive `if marker in chunk` misses it completely and
leaks the entire trace into the chat.

The fix is a hold-back: keep the last (len(longest marker) - 1) characters in a buffer and
only release text that cannot possibly be the start of a marker. That costs a few
characters of latency at the tail of each section and nothing else.

WHAT THIS MODULE DELIBERATELY DOES NOT DO

It does not validate the trace, require it, or care whether it is well-formed JSON. A model
that emits no trace produces a document and an issue summary, and the chat is unaffected —
the person sees the same thing either way. The artefacts are a platform capability, never a
precondition for the reply working.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

# Section markers, in emission order. Each must sit alone on its own line.
MARKERS = ("===ISSUE_SUMMARY===", "===TRACE===", "===READY_WORDING===")
SECTIONS = ("document", "issues", "trace", "ready")

_HOLDBACK = max(len(m) for m in MARKERS) - 1


@dataclass
class SplitStream:
    """Feed it deltas; it tells you what to forward to chat and keeps the rest.

        s = SplitStream()
        for ev in model_stream:
            visible = s.feed(ev["text"])
            if visible:
                yield sse(visible)
        s.close()
        s.document, s.issues, s.trace, s.trace_json
    """

    _section: int = 0
    _buf: str = ""
    _parts: list[list[str]] = field(default_factory=lambda: [[] for _ in SECTIONS])

    # ------------------------------------------------------------------ feed --
    def feed(self, text: str) -> str:
        """Absorb a delta. Returns the substring safe to show in chat (possibly '')."""
        if not text:
            return ""
        self._buf += text
        visible: list[str] = []

        while True:
            if self._section >= len(MARKERS):
                # past the last marker: everything is captured, nothing is shown
                self._parts[self._section].append(self._buf)
                self._buf = ""
                break

            marker = MARKERS[self._section]
            idx = self._buf.find(marker)

            if idx == -1:
                # No complete marker. Release everything that cannot be its start.
                safe_len = max(0, len(self._buf) - _HOLDBACK)
                if safe_len:
                    chunk, self._buf = self._buf[:safe_len], self._buf[safe_len:]
                    self._parts[self._section].append(chunk)
                    if self._section == 0:
                        visible.append(chunk)
                break

            # Marker found: close this section, drop the marker itself, continue.
            before, self._buf = self._buf[:idx], self._buf[idx + len(marker):]
            self._parts[self._section].append(before)
            if self._section == 0:
                visible.append(before)
            self._section += 1
            # loop again — the next marker may already be in the buffer

        return "".join(visible)

    # ----------------------------------------------------------------- close --
    def close(self) -> str:
        """Flush the hold-back at end of stream. Returns any final visible text."""
        tail, self._buf = self._buf, ""
        if not tail:
            return ""
        self._parts[self._section].append(tail)
        return tail if self._section == 0 else ""

    # ------------------------------------------------------------- artefacts --
    @property
    def ready(self) -> str:
        """The ready wording a draft was asked to add after the trace, or empty."""
        return "".join(self._parts[3]).strip()

    @property
    def document(self) -> str:
        return "".join(self._parts[0]).strip()

    @property
    def issues(self) -> str:
        return "".join(self._parts[1]).strip()

    @property
    def trace(self) -> str:
        return "".join(self._parts[2]).strip()

    @property
    def has_artefacts(self) -> bool:
        """True where the model actually separated its output. False is normal and fine."""
        return self._section > 0

    @property
    def trace_json(self) -> dict | None:
        """The trace parsed, or None. A malformed trace is never an error the person sees —
        it means the mechanical checks cannot run for this generation, and that is recorded
        rather than raised."""
        raw = self.trace
        if not raw:
            return None
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1]
            if raw.rstrip().endswith("```"):
                raw = raw.rstrip()[:-3]
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return None

    def artefacts(self) -> dict:
        """Everything, for persistence."""
        return {
            "document": self.document,
            "issues": self.issues,
            "trace_raw": self.trace,
            "trace": self.trace_json,
            "separated": self.has_artefacts,
            "trace_parsed": self.trace_json is not None,
        }


def split_text(text: str) -> dict:
    """Non-streaming convenience, for text already complete (a stored reply, a rerun)."""
    s = SplitStream()
    s.feed(text)
    s.close()
    return s.artefacts()
