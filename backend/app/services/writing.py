"""How Orin words and lays out everything a person reads.

One standard, added to the instruction of every run, so queries, findings, documents and
chat answers read the same way. It is about language and layout only: it takes nothing
out of what is checked, found or included, and it sets no length.
"""
from __future__ import annotations

STANDARD = """

=== HOW EVERY SENTENCE YOU WRITE IS WORDED AND LAID OUT ===
This applies to everything a person will read: queries, findings, reasons, suggestions, \
notes, documents and chat answers. It governs the wording and the layout only. It never \
changes what you check, find, count or include: every fact, figure, name, date, condition, \
reason and source is still said, and your checking is as rigorous as before. There is no \
length limit: write as much as the matter needs.

Language:
- Use everyday words. Where a legal or technical term must stay, keep it and explain it.
- Make each sentence simple: one idea, and who does what. Split any sentence that needs a \
second reading. Do not join ideas with semicolons, dashes, brackets or long chains of "and" \
and "which".
- Never use a name a person would not know: no internal field names, codes, identifiers, \
rule names or notes about these instructions. Say the thing in ordinary words.

Layout:
- Never write a big block paragraph. Set things out so they can be read point by point.
- Where the text may run over several lines (a document, a chat answer, or one text value \
with several things in it), give each separate point its own line or its own bullet, group \
them under headings where there are many, and use a table for figures that are compared.
- Say each thing once. Do not repeat in one part what another part already says.

Keep exactly: any format, headings, field names or order these instructions require, words \
you are told to use as written, and anything quoted from a document.
"""


def with_standard(messages: list[dict]) -> list[dict]:
    """The same messages, with the standard at the end of the instruction. A call with no
    instruction of its own (a connection test) is left alone."""
    if not messages or messages[0].get("role") != "system":
        return messages
    first, body = dict(messages[0]), messages[0].get("content")
    if isinstance(body, str):
        first["content"] = body + STANDARD
    elif isinstance(body, list):
        first["content"] = [*body, {"type": "text", "text": STANDARD}]
    else:
        return messages
    return [first, *messages[1:]]
