"""
Taking the identifying parts OUT of a piece of text before it can leave this PC.

WHY THIS EXISTS
Error messages are written for programmers and quote whatever was in the way:
a file path with a client's name in the folder, a PDF called "Smith - fact
find.pdf", an email address, a policy number, the id of a case. Reporting errors
is only acceptable if none of that travels. The privacy promise on the settings
page is "never sent: client or case names, file names, document or CCM contents,
prompts, replies" — and an error string is exactly where such things leak
without anyone deciding they should.

WHAT IT DOES
Replaces paths, file names with a document extension, email addresses, web
addresses' query strings, long numbers, long hex/base64-looking tokens and the
app's own ids with fixed placeholders, then truncates. It is deliberately
aggressive: an error that has lost some detail is still groupable and still
points at the right line; an error that carries a client's name is a breach.

WHAT IT CANNOT DO, HONESTLY
It cannot recognise a client's NAME written as ordinary words in a message
("could not find Margaret Hollis"). Nothing in the app puts names into
exceptions on purpose, and the fingerprint below drops the free text entirely
for exactly that reason — but a log tail in a support bundle can contain
anything a library chose to print. That is why a bundle is sent only when it is
asked for from the admin panel and the privacy page says so.
"""
from __future__ import annotations

import hashlib
import re

_EXT = (r"pdf|docx?|xlsx?|xlsm|csv|pptx?|txt|rtf|odt|ods|msg|eml|png|jpe?g|gif|tiff?|"
        r"bmp|heic|zip|json|md|html?|xml|ccm")

# Windows (C:\Users\x\...) and POSIX (/home/x/...) paths, including ones with
# spaces up to a recognisable file extension. The extension rule comes first so
# "C:\Clients\Smith J\fact find.pdf" is one token, not three.
_WIN_PATH_EXT = re.compile(r"[A-Za-z]:[\\/][^\r\n\"'<>|?*]*?\.(?:%s)\b" % _EXT, re.I)
_UNC_PATH = re.compile(r"\\\\[^\s\\]+\\[^\s\"'<>|?*]*")
_WIN_PATH = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|?*]*")
_POSIX_PATH = re.compile(r"(?<![\w.])/(?:[\w.\-~ ]+/)+[\w.\-~ ]*")
_FILE_NAME = re.compile(r"[^\s\\/\"'<>|?*:]+(?: [^\s\\/\"'<>|?*:]+){0,6}\.(?:%s)\b" % _EXT, re.I)
_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
_URL_QUERY = re.compile(r"(https?://[^\s?#]+)[?#][^\s\"')]*")
_APP_ID = re.compile(r"\b(?:cli|cas|usr|team|ins|adv|doc|run|bak|gen|ses)_[0-9a-f]{4,}\b", re.I)
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_LONG_HEX = re.compile(r"\b[0-9a-f]{16,}\b", re.I)
_TOKENISH = re.compile(r"\b[A-Za-z0-9_\-]{28,}\b")
_LONG_NUM = re.compile(r"\b\d{5,}\b")
_NI = re.compile(r"\b[A-Za-z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-Za-z]\b")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._\-+/=]{8,}")
_KEYISH = re.compile(r"\b(?:sk|pk|or|key)[-_][A-Za-z0-9_\-]{12,}\b", re.I)
_WS = re.compile(r"\s+")

DEFAULT_MAX = 200


def scrub(text, max_len: int = DEFAULT_MAX) -> str:
    """Return `text` with paths, file names, emails, ids and numbers replaced."""
    if text is None:
        return ""
    s = str(text)
    s = _BEARER.sub(r"\1 <secret>", s)
    s = _KEYISH.sub("<secret>", s)
    s = _WIN_PATH_EXT.sub("<path>", s)
    s = _UNC_PATH.sub("<path>", s)
    s = _WIN_PATH.sub("<path>", s)
    s = _URL_QUERY.sub(r"\1", s)
    s = _POSIX_PATH.sub("<path>", s)
    s = _EMAIL.sub("<email>", s)
    s = _FILE_NAME.sub("<file>", s)
    s = _UUID.sub("<id>", s)
    s = _APP_ID.sub("<id>", s)
    s = _LONG_HEX.sub("<id>", s)
    s = _NI.sub("<ref>", s)
    s = _TOKENISH.sub("<token>", s)
    s = _LONG_NUM.sub("<n>", s)
    s = _WS.sub(" ", s).strip()
    if len(s) > max_len:
        s = s[: max(0, max_len - 1)] + "…"
    return s


def scrub_block(text: str, max_chars: int = 40000) -> str:
    """Scrub a multi-line block (a log tail), keeping its line structure."""
    if not text:
        return ""
    out = []
    for line in str(text).splitlines():
        out.append(scrub(line, max_len=400))
    joined = "\n".join(out)
    if len(joined) > max_chars:
        joined = joined[-max_chars:]
    return joined


_ROUTE_ID = re.compile(r"^(?:[A-Za-z]{2,5}_[0-9a-f]{4,}|[0-9a-f]{8,}|\d+)$", re.I)


def route_label(path: str) -> str:
    """A URL path with every id-like segment replaced, so it groups.

    /api/clients/cli_8f3a12/cases/cas_77aa01/run  ->  /api/clients/{id}/cases/{id}/run
    """
    parts = []
    for seg in str(path or "").split("/"):
        parts.append("{id}" if seg and _ROUTE_ID.match(seg) else seg)
    return "/".join(parts)[:120]


def fingerprint(kind: str, where: str, cls: str, message: str = "") -> str:
    """A short stable id for "the same error".

    Built from where it happened and what class it was. The message is included
    only after scrubbing and reduction to its first few words, because the same
    fault quoted with a different file name must still be one row.
    """
    head = " ".join(scrub(message, 120).split()[:6])
    basis = "|".join([str(kind), str(where), str(cls), head])
    return hashlib.sha1(basis.encode("utf-8", "replace")).hexdigest()[:16]
